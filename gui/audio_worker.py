"""
AudioWorker: QThread-based audio processing for real-time transcription.
Adapts existing translator.py logic for non-blocking GUI operation.
Enhanced with automatic reconnection capabilities.
"""

import logging
import sys
from datetime import datetime
import json
import urllib.request
import urllib.error
import shutil
from PySide6.QtCore import QThread, Signal
import subprocess
import numpy as np

# Import existing modules from parent directory
import os
parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if parent_dir not in sys.path:
    sys.path.insert(0, parent_dir)

# Import shared utilities
from core.utils import (
    add_torch_lib_to_dll_search_path,
    add_windows_cuda_search_paths,
    confidence_from_logprobs,
    faster_whisper_decode_options,
    load_faster_whisper_model,
    torch_cuda_available,
)
from core.states import ConnectionState, ProcessingState
from core.auto_save import create_auto_save_manager
from core.config import AutoSaveConfig
from core.logging_config import SessionLog
from core.performance_monitor import PerformanceMonitor
from core.process_manager import ProcessManager
from core.repetition import drop_false_repeats
from core.retry_policy import (
    OFFLINE_RETRY_INTERVAL_SECONDS,
    POST_CONNECT_OFFLINE_TIMEOUT_SECONDS,
    OfflineRetryPolicy,
    PermanentStreamError,
    StreamUnavailableError,
    wait_for_retry_delay,
)
from core.stream_source import (
    build_proxy_url, direct_url_proxy_problem, is_recording, is_twitch_url, open_stream_audio, resolve_recording,
    streamlink_url,
)
from core.audio_reader import PcmReader, SAMPLE_RATE
from core.segmenter import PauseSegmenter
from core.streaming import StreamingTranscriber, ends_sentence
from core.model_download import DownloadCancelled, fetch_faster_whisper, fetch_openai_whisper
from core.whisper_cpp import load_whisper_cpp, transcribe_whisper_cpp
from core.whisper_options import decode_task, is_english_only, model_problem

# Catch-up policy when the model can't keep up with the stream
MAX_MERGED_INTERVALS = 3   # process up to this many intervals in one model call when behind
MAX_CHUNK_SECONDS = 30     # Whisper's context window
MAX_LAG_SECONDS = 30       # beyond this backlog, skip old audio and resume at live
LANGUAGE_LOCK_CHUNKS = 3   # consecutive agreeing detections before the language is locked
STREAM_STEP_SECONDS = 0.5      # streaming mode: new audio per model pass
STREAM_MAX_LINE_SECONDS = 3.0  # streaming mode: show confirmed words at least this often
STREAM_PAUSE_SECONDS = 1.0     # streaming mode: silence this long ends an utterance
STREAM_KEEP_AFTER_PAUSE_SECONDS = 0.3  # audio kept after a pause in case a word starts


def _hidden_subprocess_kwargs():
    """Keep console child processes hidden when the GUI is launched with pythonw."""
    if os.name != 'nt':
        return {}

    startupinfo = subprocess.STARTUPINFO()
    startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    return {
        'creationflags': subprocess.CREATE_NO_WINDOW,
        'startupinfo': startupinfo,
    }


def _popen_hidden(args, **kwargs):
    flags = kwargs.pop('creationflags', 0)
    kwargs.update(_hidden_subprocess_kwargs())
    if flags:
        kwargs['creationflags'] = kwargs.get('creationflags', 0) | flags
    return subprocess.Popen(args, **kwargs)


from translator import RingBuffer
from vad import VAD



class AudioWorker(QThread):
    """
    QThread worker for audio processing that runs independently of GUI thread.
    Emits signals for transcript updates and status changes.
    Enhanced with automatic reconnection capabilities.
    """
    
    # Signals for GUI communication
    # text, timestamp, language, original_text, translated_text, confidence (0-1, -1 = unknown)
    transcript_ready = Signal(str, str, str, str, str, float, float, float)  # includes media start/end
    stream_status_changed = Signal(str)  # status message
    error_occurred = Signal(str)  # terminal failures only
    log_warning = Signal(str)
    save_warning = Signal(str)  # empty when a failed write is recovered
    model_loading_progress = Signal(int)  # progress percentage
    connection_lost = Signal()  # connection lost signal
    reconnection_attempt = Signal(int, int)  # attempt_number, max_attempts (0 means unlimited)
    reconnection_success = Signal()  # successful reconnection
    reconnection_failed = Signal(str)  # final reconnection failure
    twitch_status_changed = Signal(str)  # twitch token usage/status updates
    debug_log = Signal(str)  # debug messages for Advanced tab
    performance_metrics = Signal(dict)  # performance metrics updates
    device_changed = Signal(str)  # current device status
    
    def __init__(self, config):
        super().__init__()
        self.config = config
        self.should_stop = False
        
        # Process management
        self.ffmpeg_process = None
        self._stream_audio = None  # Streamlink reader feeding ffmpeg
        self._twitch_token_checked = False
        self._active_backend = (config.get("faster_whisper_args"), config.get("whisper_cpp_args"))
        self.loading_model = False  # read by the window when it closes
        # Optional language lock: stop auto-detecting once one language is stable
        self._locked_language = None
        self._recent_languages = []
        self.process_manager = ProcessManager(timeout=5)  # 5 second timeout for cleanup
        self._reader = None
        self._recording = False
        self._media_seconds = 0.0
        self._connection_offset = 0.0
        self._file_warning = False
        self._vad_warning = None  # shown once, on the first connection

        # Audio processing state
        self._rolling_audio = None
        self._rolling_max_samples = 0
        self.current_device = None
        self.whisper_model_name = None
        
        # State management using enums
        self.connection_state = ConnectionState.DISCONNECTED
        self.processing_state = ProcessingState.IDLE
        
        # Auto-reconnection settings
        self.auto_reconnect_enabled = config.get('auto_reconnect_enabled', True)
        self._reconnect_requested = False  # set from the GUI thread by force_reconnect()
        
        # Reconnection tracking
        self.reconnect_attempts = 0
        self.initial_connection_successful = False
        self.is_reconnecting = False  # Legacy compatibility
        self.retry_policy = OfflineRetryPolicy()
        
        # Performance monitoring
        self.performance_monitor = PerformanceMonitor()
        
        # Dual processing configuration
        self.enable_dual_processing = config.get('enable_dual_processing', True)  # Enable by default when needed
        
        # Filesystem operations run on the worker thread after signals are wired.
        self.auto_save_manager = None
        self._session_log = None

    def _log_event(self, message, level=logging.INFO):
        if self._session_log is not None:
            try:
                self._session_log.write(level, message)
            except OSError:
                self._close_log()
                self.log_warning.emit("Log write failed. Check the log folder and available disk space.")

    def _close_log(self):
        log, self._session_log = self._session_log, None
        if log is not None:
            try:
                log.close()
            except OSError:
                self.log_warning.emit("Could not finish writing the log file.")

    def _prepare_output(self):
        if self.config.get("save_logs"):
            try:
                self._session_log = SessionLog(AutoSaveConfig(
                    save_logs=True,
                    log_folder=self.config.get("log_folder", "./logs"),
                    log_level=self.config.get("log_level", "INFO"),
                ))
                self._log_event("Session started")
            except (OSError, ValueError):
                self.log_warning.emit("Could not start logging. Check the log folder and permissions.")
        if self.config.get("save_transcripts") and self.auto_save_manager is None:
            try:
                self.auto_save_manager = create_auto_save_manager(AutoSaveConfig(
                    save_transcripts=True,
                    transcript_folder=self.config.get("transcript_folder", "./transcripts"),
                    transcript_format=self.config.get("transcript_format", "txt"),
                ))
            except Exception as exc:
                self._save_failed(exc)

    def _save_failed(self, exc):
        self._file_warning = True
        self._log_event("Transcript write failed", logging.ERROR)
        message = f"Auto-save failed: {exc}"
        self.save_warning.emit(message)
        self._debug(message)

    def _publish_caption(self, text, language, confidence, start, end, original="", translation=""):
        if not text.strip():
            return
        if self.config.get("task") == "translate":
            translation = translation or text
            if language == "en":
                original = original or text
        else:
            original = original or text
        timestamp = datetime.now().strftime("%H:%M:%S")
        start += self._connection_offset
        end += self._connection_offset
        self._log_event(f"Caption at {start:.3f} to {end:.3f} seconds", logging.DEBUG)
        self.transcript_ready.emit(text, timestamp, language, original, translation, confidence, start, end)
        self._save_entry(text, timestamp, language, confidence, original_text=original,
                         translated_text=translation, start_seconds=start, end_seconds=end)

    def _save_entry(self, *args, **kwargs):
        if self.auto_save_manager is None:
            return
        try:
            self.auto_save_manager.add_transcript_entry(*args, **kwargs)
            if self._file_warning:
                self._log_event("Transcript writing resumed")
                self._file_warning = False
                self.save_warning.emit("")
        except Exception as exc:
            self._save_failed(exc)

    def _finalize_output(self):
        if self.auto_save_manager is not None:
            try:
                saved_file = self.auto_save_manager.finalize_session()
                if saved_file:
                    if self._file_warning:
                        self.save_warning.emit("")
                    self._log_event("Transcript finalized")
                    self._debug(f"Transcript saved to: {saved_file}")
            except Exception as exc:
                self._save_failed(exc)

    def _report_backend(self, message):
        self._log_event("Switching model backend to CPU", logging.WARNING)
        self.stream_status_changed.emit(message)
        self._debug(message)

    def _debug(self, message: str):
        """Send diagnostic messages to the GUI debug log, with optional console mirroring."""
        self.debug_log.emit(message)
        if os.environ.get("STREAM_WHISPERER_DEBUG_CONSOLE") == "1":
            print(message)

    def _set_connection_state(self, state: ConnectionState):
        """Update connection state and emit status signals"""
        self.connection_state = state
        
        # Emit appropriate signals based on state
        if state == ConnectionState.CONNECTING:
            self.stream_status_changed.emit("Connecting to stream...")
        elif state == ConnectionState.CONNECTED:
            self.stream_status_changed.emit("Connected - Processing audio")
        elif state == ConnectionState.RECONNECTING:
            self.stream_status_changed.emit(f"Reconnecting... (attempt {self.reconnect_attempts}, unlimited)")
            self.reconnection_attempt.emit(self.reconnect_attempts, 0)
        elif state == ConnectionState.FAILED:
            self.stream_status_changed.emit("Connection failed")
        elif state == ConnectionState.DISCONNECTED:
            self.stream_status_changed.emit("Disconnected")
        elif state == ConnectionState.STOPPING:
            self.stream_status_changed.emit("Stopping...")
    
    def _set_processing_state(self, state: ProcessingState):
        """Update processing state"""
        self.processing_state = state
        
        # Emit progress signals for model loading
        if state == ProcessingState.LOADING_MODEL:
            self.model_loading_progress.emit(50)  # Intermediate progress
        elif state == ProcessingState.PROCESSING_AUDIO:
            self.model_loading_progress.emit(100)  # Complete
        
    def run(self):
        """An attempt owns one stream. The entire run owns one output session."""
        try:
            if self.should_stop:
                return
            self._prepare_output()
            if not shutil.which("ffmpeg"):
                raise PermanentStreamError("FFmpeg was not found. Install it and add it to PATH.")
            self._recording = is_recording(self.config.get("url", ""), self.config.get("direct_url", False))
            while not self.should_stop:
                try:
                    self._log_event("Opening stream")
                    if self._establish_connection() and not self._stop_reading():
                        self._process_audio_stream()
                        if self._recording and self._stream_audio is not None and not self._stop_reading():
                            self._stream_audio.check_recording()
                            self.stream_status_changed.emit("Recording finished")
                except (StreamUnavailableError, ConnectionError, TimeoutError) as exc:
                    if self.should_stop:
                        break
                    if not self._reconnect_requested:
                        if not self.auto_reconnect_enabled or self._recording:
                            self._log_event("Could not open or read the stream", logging.ERROR)
                            self.error_occurred.emit(str(exc))
                            break
                        self._log_event("Stream interrupted", logging.WARNING)
                        self.stream_status_changed.emit(f"Connection interrupted: {exc}")
                finally:
                    self.cleanup()

                if self.should_stop:
                    break
                if self._reconnect_requested:
                    self._reconnect_requested = False
                    self.is_reconnecting = True
                    self.stream_status_changed.emit("Reconnecting now…")
                    continue
                if self._recording or not self.auto_reconnect_enabled:
                    break
                if not self._should_attempt_reconnection():
                    self._emit_reconnect_stop_status()
                    break
                if not self._attempt_reconnection():
                    break
        except Exception as exc:
            if not self.should_stop:
                self._log_event(f"Session failed ({type(exc).__name__})", logging.ERROR)
                self.error_occurred.emit(str(exc) or type(exc).__name__)
        finally:
            try:
                self._finalize_output()
                self._log_event("Session ended")
            finally:
                self._close_log()

    def _establish_connection(self):
        """Configure the pipeline, reusing the same backend across stream attempts."""
        if self.is_reconnecting:
            self.stream_status_changed.emit(
                f"Reconnecting... (attempt {self.reconnect_attempts}, unlimited)"
                if self.reconnect_attempts else "Reconnecting...")
        else:
            self.stream_status_changed.emit("Initializing...")

        # Extract configuration
        url = self.config.get('url')
        if not url:
            raise ValueError("No URL provided")

        model_name = self.config.get('model', 'small')
        language = self.config.get('language')
        task = self.config.get('task', 'transcribe')
        problem = model_problem(model_name, task, language)
        if problem:
            raise ValueError(problem)
        if is_english_only(model_name):
            language = "en"
        interval = self.config.get('interval', 5)
        if not 1 <= interval <= 30:
            raise ValueError("Choose an interval between 1 and 30 seconds")
        history_buffer_size = self.config.get('history_buffer_size', 0)
        preferred_quality = self.config.get('preferred_quality', 'audio_only')
        use_vad = self.config.get('use_vad', True)
        direct_url = self.config.get('direct_url', False)
        faster_whisper_args = self.config.get('faster_whisper_args')
        whisper_cpp_args = self.config.get('whisper_cpp_args')

        # Store for processing loop
        self.processing_config = {
            'interval': interval,
            'history_buffer_size': history_buffer_size,
            'use_vad': use_vad,
            'language': language,
            'faster_whisper_args': faster_whisper_args,
            'whisper_cpp_args': whisper_cpp_args,
            'decode_options': {k: v for k, v in self.config.items()
                             if k in ['beam_size', 'best_of', 'task']}
        }
        if 'task' in self.config:
            self.processing_config['decode_options']['task'] = decode_task(model_name, task, language)

        # Prepare rolling buffer parameters (history + current interval)
        self._rolling_audio = np.zeros(0, dtype=np.float32)
        # include current interval + history seconds
        self._rolling_max_samples = int((interval + max(0, history_buffer_size)) * 16000)

        if not direct_url:
            url = streamlink_url(url)

        # Refuse a proxy that can't be used before anything reaches the network.
        proxy_config = self._proxy_config()
        self._proxy_url(proxy_config, url, direct_url)

        # Preflight: validate the Twitch token once per session, not on every reconnect
        # (it is a blocking HTTP request with a 5 s timeout)
        try:
            if not direct_url and is_twitch_url(url) and not self._twitch_token_checked:
                self._twitch_token_checked = True
                token = self.config.get('twitch_auth_token')
                if token and self.config.get("proxy_enabled"):
                    self.twitch_status_changed.emit("Proxy enabled, skipping separate token check")
                elif token:
                    self._validate_twitch_token(token)
                else:
                    self.twitch_status_changed.emit('No Twitch token set (optional)')
        except Exception:
            # Don’t block on validation issues
            pass

        if self._stop_reading():
            return False

        if not hasattr(self, 'model'):
            self.loading_model = True
            try:
                self._load_model(model_name, faster_whisper_args, whisper_cpp_args, use_vad)
            except DownloadCancelled:
                return False
            except (TimeoutError, ConnectionError) as exc:
                self._debug(f"Model download failed: {exc}")
                raise PermanentStreamError("Model download failed. Check the network and model location.") from exc
            finally:
                self.loading_model = False

        if self.should_stop or self._reconnect_requested:
            return False
        self.processing_config['faster_whisper_args'], self.processing_config['whisper_cpp_args'] = self._active_backend
        # Open stream connection
        self.stream_status_changed.emit("Connecting to stream..." if not self.is_reconnecting else "Reestablishing stream connection...")
        self.ffmpeg_process, _ = self.open_stream_with_proxy(
            url, direct_url, preferred_quality, proxy_config
        )

        if not self.is_reconnecting:
            self.model_loading_progress.emit(100)

        self.stream_status_changed.emit("Waiting for audio...")
        return True

    def _download_progress(self, model_name):
        """Callback that shows a download as a percentage and in MB."""
        shown = None

        def report(done, total):
            nonlocal shown
            percent = min(100, done * 100 // total) if total else 0
            if (percent, done // 10**6) == shown:
                return
            shown = (percent, done // 10**6)
            self.model_loading_progress.emit(percent)
            self.stream_status_changed.emit(
                f"Downloading model {model_name}: {done / 1e6:,.0f} of {total / 1e6:,.0f} MB ({percent}%)")
        return report

    def _downloaded(self):
        if self.should_stop:
            raise DownloadCancelled()
        self.stream_status_changed.emit("Loading model...")

    def _fetch_faster_whisper(self, identifier):
        name = self.config.get("model") or identifier
        path = fetch_faster_whisper(identifier, lambda: self.should_stop, self._download_progress(name))
        self._downloaded()
        return path

    def _load_model(self, model_name, faster_whisper_args, whisper_cpp_args, use_vad):
        """Load once for this session, independently of the stream connection."""
        self.stream_status_changed.emit("Loading model...")
        if not self.is_reconnecting:
            self.model_loading_progress.emit(20)

        # Ensure Torch + (optionally) CUDA/cuDNN DLLs are discoverable on Windows (best-effort)
        try:
            add_torch_lib_to_dll_search_path()
        except Exception:
            pass
        try:
            add_windows_cuda_search_paths()
        except Exception:
            pass

        faster_whisper_load_error = None
        if faster_whisper_args:
            identifier = faster_whisper_args.get("model_id") or faster_whisper_args.get("model_path") or model_name
            try:
                self.model, self.current_device = load_faster_whisper_model(
                    identifier, self.config.get("device", "auto"), faster_whisper_args.get("compute_type"),
                    report=self._report_backend, fetch=self._fetch_faster_whisper,
                )
                self.device_changed.emit(self.current_device)
                self.stream_status_changed.emit(f"Loaded Faster-Whisper on {self.current_device}")
            except ImportError as exc:
                faster_whisper_load_error = exc
                faster_whisper_args = None
        elif whisper_cpp_args:
            if sys.platform != "darwin":
                self.stream_status_changed.emit("Whisper.cpp Metal requires macOS. Using standard Whisper.")
                whisper_cpp_args = None
            else:
                try:
                    self._activate_whisper_cpp(model_name, whisper_cpp_args)
                except (ImportError, TypeError, AttributeError):
                    self.stream_status_changed.emit("Whisper.cpp unavailable. Using standard Whisper.")
                    whisper_cpp_args = None
        if not faster_whisper_args and not whisper_cpp_args:
            # Use standard OpenAI Whisper (if neither faster-whisper nor whisper.cpp are available/working)
            try:
                import whisper
            except ImportError as e:
                message = (
                    "OpenAI Whisper is not installed. Select a Faster-Whisper model/backend "
                    "or install openai-whisper."
                )
                if faster_whisper_load_error:
                    message += f" Faster-Whisper load error: {faster_whisper_load_error}"
                raise ImportError(message) from e
            import torch

            # Determine device from config with MPS support
            device_setting = self.config.get('device', 'auto')
            if device_setting == 'auto':
                # Prefer CUDA, then MPS on macOS, then CPU
                if torch_cuda_available(torch):
                    device = "cuda"
                elif hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
                    os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")
                    device = "mps"
                else:
                    device = "cpu"
            elif device_setting == 'cuda' and not torch_cuda_available(torch):
                self._report_backend("CUDA unavailable for Whisper. Using CPU.")
                device = 'cpu'
            else:
                device = device_setting
            self.whisper_model_name = model_name
            fetch_openai_whisper(model_name, whisper, lambda: self.should_stop, self._download_progress(model_name))
            self._downloaded()
            try:
                self.model = whisper.load_model(model_name, device=device)
                self.current_device = device
            except Exception:
                if device not in ("mps", "cuda"):
                    raise
                if device == "mps" and sys.platform == "darwin":
                    try:
                        whisper_cpp_args = {"model_name": model_name, "use_gpu": True}
                        self._activate_whisper_cpp(model_name, whisper_cpp_args)
                    except Exception:
                        whisper_cpp_args = None
                if not whisper_cpp_args:
                    self._report_backend(f"Could not load Whisper on {device}. Using CPU.")
                    self.model = whisper.load_model(model_name, device="cpu")
                    self.current_device = "cpu"
            if not whisper_cpp_args:
                self.stream_status_changed.emit(f"Loaded Whisper model '{model_name}' on {self.current_device}")
                self.device_changed.emit(self.current_device)

        # Keep the actual backend across reconnects, including a fallback.
        self._active_backend = (faster_whisper_args or None, whisper_cpp_args or None)

        if not self.is_reconnecting:
            self.model_loading_progress.emit(60)

        # Initialize VAD
        if use_vad and not self.should_stop:
            self.vad = VAD()
            if self.vad.warning:
                self._vad_warning = self.vad.warning
                self._log_event(self._vad_warning, logging.WARNING)
                self._debug(self._vad_warning)

        if not self.is_reconnecting:
            self.model_loading_progress.emit(80)

    def _activate_whisper_cpp(self, model_name, options):
        name = options.get("model_name", model_name)
        use_gpu = options.get("use_gpu", True)
        self.model = load_whisper_cpp(name, use_gpu)
        self.current_device = "metal" if use_gpu else "cpu"
        self.device_changed.emit(self.current_device)
        self.stream_status_changed.emit(f"Loaded whisper.cpp model '{name}'")
        self._active_backend = (None, options)
        self.processing_config["whisper_cpp_args"] = options

    def _transcribe_whisper(self, audio, language, decode_options, previous_text):
        """Handle standard Whisper and its macOS runtime fallbacks."""
        translate = decode_options.get("task") == "translate"
        if self.processing_config.get("whisper_cpp_args"):
            return transcribe_whisper_cpp(self.model, audio, language, translate)

        options = dict(decode_options, language=language, without_timestamps=True,
                       prefix="".join(previous_text.get_all()))
        try:
            return self.model.transcribe(audio, **options)
        except Exception as exc:
            if self.current_device != "mps" or not (
                isinstance(exc, NotImplementedError) or any(word in str(exc) for word in ("MPS", "sparse", "aten::"))
            ):
                raise
        name = self.whisper_model_name or self.config.get("model", "small")
        if sys.platform == "darwin":
            try:
                self._activate_whisper_cpp(name, {"model_name": name, "use_gpu": True})
                return transcribe_whisper_cpp(self.model, audio, language, translate)
            except Exception:
                self._debug("Could not switch from MPS to whisper.cpp.")

        import whisper
        self._report_backend("MPS operation unsupported. Switching Whisper to CPU.")
        self.model = whisper.load_model(name, device="cpu")
        self.current_device = "cpu"
        self.device_changed.emit("cpu")
        self._active_backend = (None, None)
        self.processing_config["whisper_cpp_args"] = None
        return self.model.transcribe(audio, **options)

    def _stop_reading(self):
        return self.should_stop or self._reconnect_requested

    def _connected(self):
        self._connection_offset = self._media_seconds
        self._log_event("Audio received")
        first = not self.initial_connection_successful
        self.initial_connection_successful = True
        self.retry_policy.mark_connected()
        if self.is_reconnecting:
            self.reconnection_success.emit()
        self.is_reconnecting = False
        self.reconnect_attempts = 0
        # Say it here, once: anything shown while loading is replaced within moments
        warning, self._vad_warning = self._vad_warning, None
        self.stream_status_changed.emit(f"Connected. {warning}" if warning else "Connected - Processing audio...")
        if first and self.auto_save_manager:
            try:
                self.auto_save_manager.start_new_session()
            except Exception as exc:
                self._save_failed(exc)

    def _process_audio_streaming(self, reader, language, use_vad, decode_options):
        """
        Experimental streaming captions (faster-whisper only): re-transcribe a growing
        buffer every STREAM_STEP_SECONDS and show words once two passes agree on them.
        Dual processing and the history buffer do not apply in this mode.
        """
        streamer = StreamingTranscriber(
            self.model,
            language=language or self._locked_language,
            task=decode_options.get('task', 'transcribe'),
            beam_size=decode_options.get('beam_size') or 1,
        )
        step_seconds = self.config.get('stream_step_seconds', STREAM_STEP_SECONDS)
        max_line_seconds = self.config.get('stream_max_line_seconds', STREAM_MAX_LINE_SECONDS)
        step_samples = int(step_seconds * SAMPLE_RATE)
        max_backlog_samples = self.config.get('max_lag_seconds', MAX_LAG_SECONDS) * SAMPLE_RATE
        self.performance_monitor.target_interval = step_seconds
        line = []  # confirmed words not yet shown

        def emit_line():
            if not line:
                return
            start, end = line[0].start, line[-1].end
            text = "".join(w.text for w in line).strip()
            line.clear()
            if not text:
                return
            detected = language or streamer.detected_language
            if self.config.get('lock_language') and not language and not self._locked_language:
                self._update_language_lock(detected, text)
                streamer.language = self._locked_language
            self._publish_caption(text, detected, streamer.last_confidence, start, end)

        consecutive_errors = 0
        speech_since_flush = False
        while not self._stop_reading():
            try:
                chunk = reader.read_chunk(step_samples, MAX_CHUNK_SECONDS * SAMPLE_RATE, max_backlog_samples,
                                          should_stop=self._stop_reading)
                if chunk is None:
                    line.extend(streamer.flush())
                    emit_line()
                    if not self.should_stop and not self._reconnect_requested:
                        self.stream_status_changed.emit("Stream ended")
                    return
                self._media_seconds = self._connection_offset + chunk.end / SAMPLE_RATE
                if chunk.dropped:
                    line.extend(streamer.flush())
                    emit_line()
                    speech_since_flush = False
                    streamer.skip_audio(chunk.dropped / SAMPLE_RATE)
                    self.stream_status_changed.emit(
                        f"Falling behind: skipped {chunk.dropped / SAMPLE_RATE:.0f}s of audio to catch up to live"
                    )

                self.performance_monitor.start_processing()
                streamer.insert_audio(chunk.audio)
                # A merged chunk can contain speech before a silent final second.
                window = max(STREAM_PAUSE_SECONDS, len(chunk.audio) / SAMPLE_RATE)
                if use_vad and hasattr(self, 'vad') and self.vad.no_speech(streamer.tail(window)):
                    # A pause ends the utterance: one last pass picks up the final words, then
                    # show everything pending. Pure silence is never transcribed.
                    if speech_since_flush:
                        line.extend(streamer.process())
                    line.extend(streamer.flush(keep_seconds=STREAM_KEEP_AFTER_PAUSE_SECONDS))
                    speech_since_flush = False
                    emit_line()
                else:
                    speech_since_flush = True
                    line.extend(streamer.process())
                    if line and (ends_sentence(line[-1]) or line[-1].end - line[0].start >= max_line_seconds):
                        emit_line()
                self.performance_monitor.end_processing(
                    len(chunk.audio) / SAMPLE_RATE, chunk.ready_time,
                    chunk.backlog / SAMPLE_RATE, chunk.end / SAMPLE_RATE)
                self.performance_metrics.emit(self.performance_monitor.get_metrics_summary())
                consecutive_errors = 0
            except Exception as e:
                if self._recording:
                    raise RuntimeError(f"Recording transcription interrupted: {e}") from e
                consecutive_errors += 1
                if consecutive_errors >= 5:
                    self.connection_lost.emit()
                    raise RuntimeError(f"Streaming transcription failed repeatedly: {e}")
                self.stream_status_changed.emit(f"Streaming transcription error (attempt {consecutive_errors}/5): {e}")

        # A stop or forced reconnect may arrive during inference, between reads.
        line.extend(streamer.flush())
        emit_line()

    def _update_language_lock(self, detected_language, text):
        """
        Lock the language once LANGUAGE_LOCK_CHUNKS consecutive speech chunks agree.
        Detection runs an extra encoder pass per chunk, roughly doubling CPU time.
        """
        if not detected_language or not text.strip():
            return
        self._recent_languages = (self._recent_languages + [detected_language])[-LANGUAGE_LOCK_CHUNKS:]
        if len(self._recent_languages) == LANGUAGE_LOCK_CHUNKS and len(set(self._recent_languages)) == 1:
            self._locked_language = detected_language
            self.stream_status_changed.emit(
                f"Language locked to '{detected_language}' (auto-detection off for this session)"
            )

    def _validate_twitch_token(self, token: str) -> bool:
        """Attempt to validate a Twitch OAuth token and emit status."""
        try:
            req = urllib.request.Request(
                'https://id.twitch.tv/oauth2/validate',
                headers={'Authorization': f'OAuth {token}'}
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                if resp.status == 200:
                    data = json.loads(resp.read().decode('utf-8'))
                    login = data.get('login')
                    if login:
                        self.twitch_status_changed.emit(f'Token valid (user: {login})')
                    else:
                        self.twitch_status_changed.emit('Token valid')
                    return True
        except urllib.error.HTTPError as he:
            if he.code == 401:
                self.twitch_status_changed.emit('Token invalid or expired')
            else:
                self.twitch_status_changed.emit(f'Token validation failed (HTTP {he.code})')
        except Exception:
            # Some tokens may not validate via this endpoint; still proceed
            self.twitch_status_changed.emit('Token validation unavailable')
        return False
    
    def _process_audio_stream(self):
        """Process the audio stream with the established connection"""
        # Initialize buffers
        interval = self.processing_config['interval']
        history_buffer_size = self.processing_config['history_buffer_size']
        use_vad = self.processing_config['use_vad']
        language = self.processing_config['language']
        faster_whisper_args = self.processing_config['faster_whisper_args']
        decode_options = self.processing_config['decode_options']
        if faster_whisper_args:
            decode_options = faster_whisper_decode_options(decode_options)

        self._recording = resolve_recording(
            self._stream_audio, self._recording, self.retry_policy.has_connected,
            lambda: self._stop_reading() or self.retry_policy.should_stop_after_timeout())
        reader = self._reader = PcmReader(self.ffmpeg_process.stdout, recording=self._recording,
                                          stall_seconds=getattr(self._stream_audio, "stall_seconds", None))
        if not reader.wait_for_audio(lambda: self._stop_reading() or self.retry_policy.should_stop_after_timeout()):
            if not self._stop_reading():
                if self._recording:
                    raise PermanentStreamError("No audio was decoded. Check the file, link and media format.")
                raise StreamUnavailableError("No audio received")
            return
        self._connected()

        if self.config.get('streaming_mode'):
            if faster_whisper_args:
                return self._process_audio_streaming(reader, language, use_vad, decode_options)
            self.stream_status_changed.emit(
                "Streaming captions need a Faster-Whisper model; using chunk mode")

        # Set target interval for performance monitor
        self.performance_monitor.target_interval = interval
        
        audio_buffer = RingBuffer((history_buffer_size // interval) + 1)
        previous_text = RingBuffer(history_buffer_size // interval)

        consecutive_errors = 0
        max_consecutive_errors = 5

        # Drain ffmpeg on a background thread so the stream keeps flowing while the model
        # runs. When behind, merge up to MAX_MERGED_INTERVALS intervals per model call;
        # beyond MAX_LAG_SECONDS of backlog, skip ahead to live.
        interval_samples = interval * SAMPLE_RATE
        merged = self.config.get('max_merged_intervals', MAX_MERGED_INTERVALS)
        max_samples = int(max(interval, min(interval * merged, MAX_CHUNK_SECONDS)) * SAMPLE_RATE)
        max_backlog_samples = self.config.get('max_lag_seconds', MAX_LAG_SECONDS) * SAMPLE_RATE
        segmenter = PauseSegmenter(interval) if self.config.get('cut_at_pauses', True) else None

        def record_chunk(chunk):
            nonlocal consecutive_errors
            self.performance_monitor.end_processing(
                len(chunk.audio) / SAMPLE_RATE, chunk.ready_time,
                chunk.backlog / SAMPLE_RATE, chunk.end / SAMPLE_RATE)
            self.performance_metrics.emit(self.performance_monitor.get_metrics_summary())
            consecutive_errors = 0

        # Main processing loop
        while not self._stop_reading():
            try:
                chunk = reader.read_chunk(interval_samples, max_samples, max_backlog_samples,
                                          should_stop=self._stop_reading, segmenter=segmenter)
                if chunk is None:
                    if not self.should_stop and not self._reconnect_requested:
                        self.stream_status_changed.emit("Stream ended")
                    return
                self._media_seconds = self._connection_offset + chunk.end / SAMPLE_RATE
                if chunk.dropped:
                    self.stream_status_changed.emit(
                        f"Falling behind: skipped {chunk.dropped / SAMPLE_RATE:.0f}s of audio to catch up to live"
                    )
                audio = chunk.audio

                # Mark start of processing for performance monitoring
                self.performance_monitor.start_processing()

                # Check for speech using VAD
                if use_vad and hasattr(self, 'vad') and self.vad.no_speech(audio):
                    record_chunk(chunk)
                    continue
                    
                audio_buffer.append(audio)
                # Update rolling buffer for Whisper path (reduces repeated concatenations)
                try:
                    if self._rolling_audio.size == 0:
                        self._rolling_audio = audio
                    else:
                        self._rolling_audio = np.concatenate((self._rolling_audio, audio))
                    # Chunks can be longer than the interval; never trim the current one
                    keep = max(self._rolling_max_samples, audio.size)
                    if self._rolling_audio.size > keep:
                        self._rolling_audio = self._rolling_audio[-keep:]
                except Exception:
                    # Fallback: reset rolling buffer on any failure
                    self._rolling_audio = audio

                # Process audio through model
                # Use rolling window (history + current interval) for all paths
                input_audio = self._rolling_audio if history_buffer_size > 0 else audio
                confidence = -1.0  # whisper.cpp paths don't report token probabilities
                clear_buffers = False  # set when Whisper reports an unreliable segment
                
                if faster_whisper_args:
                    segments, info = self.model.transcribe(
                        input_audio, language=language or self._locked_language, **decode_options
                    )
                    
                    decoded_language = language or info.language
                    segments = list(segments)
                    decoded_text = "".join(segment.text for segment in drop_false_repeats(segments))
                    confidence = confidence_from_logprobs([
                        (segment.end - segment.start, segment.avg_logprob) for segment in segments
                    ])
                            
                    new_prefix = decoded_text
                    
                else:
                    result = self._transcribe_whisper(
                        input_audio, language or self._locked_language, decode_options, previous_text,
                    )
                    decoded_language = language or result.get("language", "")
                    decoded_text = result.get("text", "")
                    confidence = confidence_from_logprobs([
                        (seg["end"] - seg["start"], seg["avg_logprob"])
                        for seg in result.get("segments", []) if "avg_logprob" in seg
                    ])
                    new_prefix = decoded_text if self.processing_config.get("whisper_cpp_args") else ""
                    for segment in result.get("segments", []):
                        if segment["temperature"] < 0.5 and segment["no_speech_prob"] < 0.6:
                            new_prefix += segment["text"]
                        else:
                            clear_buffers = True

                previous_text.append(new_prefix)

                # Unreliable segments or repetition: drop the context so prompting on it
                # doesn't cause loops (same as the CLI)
                if clear_buffers or previous_text.has_repetition():
                    audio_buffer.clear()
                    previous_text.clear()
                    self._rolling_audio = np.zeros(0, dtype=np.float32)
                    
                # Perform dual processing if needed and enabled
                original_text = ""
                translated_text = ""
                
                # Check if we need dual processing (translate mode + non-English detected + dual processing enabled)
                current_task = decode_options.get('task', 'transcribe')
                
                decoded_language = language or decoded_language
                # Ensure decoded_language is a string (handle tuple returns from some APIs)
                if isinstance(decoded_language, (tuple, list)):
                    decoded_language = str(decoded_language[0]) if decoded_language and decoded_language[0] else ""
                elif decoded_language is not None:
                    decoded_language = str(decoded_language)
                else:
                    decoded_language = ""
                
                # Apply comprehensive language normalization for GUI consistency
                original_lang = decoded_language  # For debugging
                self._debug(f"Final normalization input: '{decoded_language}' (device: {self.current_device})")
                if decoded_language:
                    # Remove any extra formatting or brackets first
                    decoded_language = decoded_language.strip('()[]')
                    # Handle common English language codes and variants
                    if decoded_language.lower() in ['english', 'en', 'en-us', 'en-gb', 'en-au', 'en-ca']:
                        decoded_language = 'en'
                    else:
                        # Handle other common formatting issues
                        decoded_language = decoded_language.lower().strip()
                
                if self.config.get('lock_language') and not language and not self._locked_language:
                    self._update_language_lock(decoded_language, decoded_text)

                # Debug logging to track language detection
                if original_lang != decoded_language:
                    self._debug(f"Language normalized: '{original_lang}' -> '{decoded_language}'")
                else:
                    self._debug(f"No normalization needed: '{decoded_language}'")
                
                needs_dual_processing = (
                    self.enable_dual_processing and 
                    current_task == 'translate' and 
                    decoded_language and 
                    decoded_language.lower() != 'en'
                )
                
                self._debug(f"Dual processing check - enabled: {self.enable_dual_processing}, task: {current_task}, language: '{decoded_language}', needs_dual: {needs_dual_processing}")
                
                if needs_dual_processing:
                    # We already have the translated text in decoded_text
                    translated_text = decoded_text
                    
                    # Now get the original text by transcribing (not translating)
                    try:
                        original_text = self._get_original_text(input_audio, decoded_language, faster_whisper_args, decode_options)
                    except (ValueError, MemoryError) as e:
                        self.debug_log.emit(f"Dual processing failed due to audio/memory error, using single result: {e}")
                        original_text = ""
                    except Exception as e:
                        self.debug_log.emit(f"Dual processing failed due to unexpected error, using single result: {e}")
                        original_text = ""
                
                self._debug(f"Emitting transcript event, language: '{decoded_language}', device: {self.current_device}")
                self._publish_caption(decoded_text, decoded_language, confidence,
                                      chunk.start / SAMPLE_RATE, chunk.end / SAMPLE_RATE,
                                      original_text, translated_text)
                record_chunk(chunk)

            except (ConnectionError, TimeoutError):
                raise
            except Exception as exc:
                if self._recording:
                    raise RuntimeError(f"Recording transcription interrupted: {exc}") from exc
                consecutive_errors += 1
                if consecutive_errors >= max_consecutive_errors:
                    raise RuntimeError(f"Transcription failed {max_consecutive_errors} times in a row: {exc}") from exc
                self.stream_status_changed.emit(
                    f"Processing error ({consecutive_errors}/{max_consecutive_errors}): {exc}"
                )

    def _should_attempt_reconnection(self):
        """Determine if we should attempt reconnection"""
        if not self.auto_reconnect_enabled:
            return False
        self.retry_policy.mark_offline()
        return not self.retry_policy.should_stop_after_timeout()
    
    def _attempt_reconnection(self):
        """Attempt to reconnect with the fixed offline retry policy."""
        self.is_reconnecting = True
        self.reconnect_attempts += 1
        self._log_event(f"Waiting before reconnect attempt {self.reconnect_attempts}", logging.WARNING)
        delay = OFFLINE_RETRY_INTERVAL_SECONDS

        self.reconnection_attempt.emit(self.reconnect_attempts, 0)
        if self.initial_connection_successful:
            elapsed = int(self.retry_policy.offline_elapsed())
            remaining = int(self.retry_policy.offline_remaining())
            self.stream_status_changed.emit(
                f"Stream offline for {elapsed}s. Retrying in {delay}s; "
                f"stopping in {remaining}s if it stays offline... (attempt {self.reconnect_attempts})"
            )
        else:
            self.stream_status_changed.emit(
                f"Channel appears offline. Retrying every {delay}s until it goes online... "
                f"(attempt {self.reconnect_attempts})"
            )
        
        # Wait before reconnection attempt
        waited = wait_for_retry_delay(
            delay,
            should_cancel=lambda: self._stop_reading() or not self.auto_reconnect_enabled,
            should_stop=self.retry_policy.should_stop_after_timeout,
        )
        if self._reconnect_requested and not self.should_stop:
            self._reconnect_requested = False  # Force Reconnect skips the rest of the wait
            return True
        if self.retry_policy.should_stop_after_timeout():
            self._emit_reconnect_stop_status()
            return False
        if not self.auto_reconnect_enabled and not self.should_stop:
            self.stream_status_changed.emit("Auto-reconnection disabled. Session ended.")
            return False
        return waited and not self.should_stop

    def _emit_reconnect_stop_status(self):
        """Emit a clear final status when the post-connect offline timeout expires."""
        if self.retry_policy.should_stop_after_timeout():
            message = (
                "Stream stayed offline/disconnected for "
                f"{POST_CONNECT_OFFLINE_TIMEOUT_SECONDS} seconds after connecting. Stopping."
            )
        else:
            message = "Auto-reconnection stopped."
        self.stream_status_changed.emit(message)
        self._log_event("Reconnect window expired", logging.ERROR)
        self.reconnection_failed.emit(message)
    
    def _proxy_config(self):
        if not self.config.get('proxy_enabled', False):
            return None
        return {
            'type': self.config.get('proxy_type'),
            'host': self.config.get('proxy_host'),
            'port': self.config.get('proxy_port'),
            'username': self.config.get('proxy_username'),
            'password': self.config.get('proxy_password')
        }

    @staticmethod
    def _proxy_url(proxy_config, stream, direct_url):
        """Build the proxy URL, or end the session if the proxy can't be used. Never go direct."""
        if proxy_config is None:
            return None
        proxy_type = proxy_config.get('type', 'http') or 'none'
        try:
            proxy_url = build_proxy_url(proxy_type, proxy_config.get('host') or "", proxy_config.get('port'),
                                        proxy_config.get('username'), proxy_config.get('password'))
        except ValueError as exc:
            raise PermanentStreamError(f"Proxy not usable: {exc}. Nothing was connected.") from None
        problem = direct_url_proxy_problem(stream, proxy_type) if direct_url else None
        if problem:
            raise PermanentStreamError(problem)
        return proxy_url

    def open_stream_with_proxy(self, stream, direct_url, preferred_quality, proxy_config=None):
        """Open the stream's audio as PCM. Returns (ffmpeg_process, None)."""
        proxy_url = self._proxy_url(proxy_config, stream, direct_url)
        if proxy_url:
            self.stream_status_changed.emit(
                f"Using proxy: {proxy_config.get('type', 'http').lower()}://"
                f"{proxy_config['host']}:{proxy_config['port']}")
        if direct_url:
            self.twitch_status_changed.emit("Direct URL mode: Twitch token not used")
            self._stream_audio = open_stream_audio(
                stream, direct_url=True, proxy_url=proxy_url, popen=_popen_hidden)
            return self._stream_audio.process, None

        twitch = is_twitch_url(stream)
        twitch_token = self.config.get('twitch_auth_token') if twitch else None
        if not twitch:
            self.twitch_status_changed.emit('Not a Twitch URL: token not used')
        elif twitch_token:
            self.twitch_status_changed.emit('Twitch token applied to Streamlink request')
        else:
            self.twitch_status_changed.emit('No Twitch token set')

        low_latency = self.config.get('twitch_low_latency', True)
        try:
            self._stream_audio = open_stream_audio(
                stream, preferred_quality,
                twitch_token=twitch_token,
                proxy_url=proxy_url,
                low_latency=low_latency,
                popen=_popen_hidden,
            )
        except (StreamUnavailableError, PermanentStreamError):
            raise
        except (FileNotFoundError, PermissionError) as exc:
            if proxy_url or twitch_token:
                raise type(exc)("Cannot start the stream. Check FFmpeg and file permissions.") from None
            raise
        except Exception:
            # A library exception may include the full proxy URL or authorization header.
            if proxy_url or twitch_token:
                raise ConnectionError("Could not open the stream. Check the connection and credentials.") from None
            raise

        self.debug_log.emit(
            f"Opened '{self._stream_audio.quality}' via Streamlink"
            f"{' (Twitch low latency)' if twitch and low_latency else ''}"
        )
        return self._stream_audio.process, None

    def _get_original_text(self, input_audio, detected_language, faster_whisper_args, decode_options):
        """Get original text by transcribing (not translating) the audio"""
        # Create transcribe-only options (remove translate task)
        transcribe_options = decode_options.copy()
        transcribe_options['task'] = 'transcribe'
        
        # Check if we're using whisper.cpp
        whisper_cpp_args = self.processing_config.get('whisper_cpp_args')
        
        if whisper_cpp_args:
            original_text = transcribe_whisper_cpp(
                self.model, input_audio, detected_language, translate=False,
            )["text"]
        elif faster_whisper_args:
            # Use faster-whisper for transcription
            segments, info = self.model.transcribe(
                input_audio, language=detected_language, **transcribe_options
            )
            
            original_text = "".join(segment.text for segment in drop_false_repeats(segments))
        else:
            # Use regular Whisper for transcription
            result = self.model.transcribe(
                input_audio,
                language=detected_language,
                without_timestamps=True,
                **transcribe_options
            )
            original_text = result.get("text", "")
        
        return original_text.strip()
    
    def stop_processing(self):
        """Request graceful shutdown"""
        self.should_stop = True
        self._set_processing_state(ProcessingState.STOPPING)
        self._request_process_stop()

    def _request_process_stop(self):
        """Signal external processes to stop without running final worker cleanup."""
        try:
            process = self.ffmpeg_process
            if process is not None and process.poll() is None:
                process.terminate()
        except Exception as e:
            self._debug(f"Process stop request failed: {e}")
        
    def enable_auto_reconnect(self, enabled=True):
        """Enable or disable auto-reconnection"""
        self.auto_reconnect_enabled = enabled
        
    def force_reconnect(self):
        """
        Ask the worker thread to drop the current connection and reconnect immediately.
        Safe to call from the GUI thread: it only sets a flag and stops ffmpeg; the
        reconnect itself runs on the worker thread.
        """
        if not self.should_stop:
            self._reconnect_requested = True
            self._request_process_stop()
        
    def cleanup(self):
        """Release one connection. Only run() finalizes the transcript."""
        if self._reader is not None:
            self._reader.close()
            self._reader = None
        process, self.ffmpeg_process = self.ffmpeg_process, None
        stream, self._stream_audio = self._stream_audio, None
        if process is not None:
            self.process_manager.register_process(process)
        try:
            self.process_manager.cleanup_all()
        finally:
            if stream is not None:
                stream.close()
