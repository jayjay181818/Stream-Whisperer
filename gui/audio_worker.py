"""
AudioWorker: QThread-based audio processing for real-time transcription.
Adapts existing translator.py logic for non-blocking GUI operation.
Enhanced with automatic reconnection capabilities.
"""

import math
import sys
import time
from datetime import datetime
import json
import urllib.request
import urllib.error
import threading
from PySide6.QtCore import QThread, Signal
import subprocess
import numpy as np
import ffmpeg

# Import existing modules from parent directory
import os
parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if parent_dir not in sys.path:
    sys.path.insert(0, parent_dir)

# Import shared utilities
from core.utils import (
    add_torch_lib_to_dll_search_path,
    get_faster_whisper_compute_type_for_device,
    add_windows_cuda_search_paths,
    ctranslate2_cuda_available,
    faster_whisper_decode_options,
    import_faster_whisper,
)
from core.states import ConnectionState, ProcessingState
from core.auto_save import create_auto_save_manager
from core.config import AutoSaveConfig
from core.performance_monitor import PerformanceMonitor
from core.process_manager import ProcessManager
from core.retry_policy import (
    OFFLINE_RETRY_INTERVAL_SECONDS,
    POST_CONNECT_OFFLINE_TIMEOUT_SECONDS,
    OfflineRetryPolicy,
    StreamUnavailableError,
    wait_for_retry_delay,
)
from core.stream_source import open_stream_audio
from core.audio_reader import PcmReader, SAMPLE_RATE
from core.streaming import StreamingTranscriber, ends_sentence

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
    kwargs.update(_hidden_subprocess_kwargs())
    return subprocess.Popen(args, **kwargs)


def _confidence_from_logprobs(scored_segments):
    """
    Duration-weighted mean token probability (0-1) for (duration, avg_logprob) pairs,
    or -1.0 when there is nothing to score.
    """
    total = sum(max(duration, 0.0) for duration, _ in scored_segments)
    if not scored_segments:
        return -1.0
    if total <= 0:
        mean_logprob = sum(lp for _, lp in scored_segments) / len(scored_segments)
    else:
        mean_logprob = sum(max(d, 0.0) * lp for d, lp in scored_segments) / total
    return math.exp(mean_logprob)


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
    transcript_ready = Signal(str, str, str, str, str, float)
    stream_status_changed = Signal(str)  # status message
    error_occurred = Signal(str)  # error message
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
        # Optional language lock: stop auto-detecting once one language is stable
        self._locked_language = None
        self._recent_languages = []
        self.process_manager = ProcessManager(timeout=5)  # 5 second timeout for cleanup
        self._cleanup_lock = threading.Lock()
        self._cleanup_done = False
        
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
        
        # Initialize auto-save manager
        try:
            auto_save_config = AutoSaveConfig(
                save_transcripts=config.get('save_transcripts', False),
                transcript_folder=config.get('transcript_folder', './transcripts'),
                transcript_format=config.get('transcript_format', 'txt'),
                save_logs=config.get('save_logs', False),
                log_folder=config.get('log_folder', './logs'),
                log_level=config.get('log_level', 'INFO')
            )
            self.auto_save_manager = create_auto_save_manager(auto_save_config)
            
            # Debug logging for auto-save setup
            if auto_save_config.save_transcripts:
                self.debug_log.emit(f"Auto-save enabled: folder='{auto_save_config.transcript_folder}', format='{auto_save_config.transcript_format}'")
            else:
                self.debug_log.emit("Auto-save is disabled in configuration")
                
        except (FileNotFoundError, PermissionError) as e:
            self.auto_save_manager = None
            error_msg = f"Failed to initialize auto-save - file system error: {str(e)}"
            print(error_msg)
            self.debug_log.emit(error_msg)
            # Still continue without auto-save rather than failing completely
        except ImportError as e:
            self.auto_save_manager = None
            error_msg = f"Failed to initialize auto-save - missing dependencies: {str(e)}"
            print(error_msg)
            self.debug_log.emit(error_msg)
            # Still continue without auto-save rather than failing completely
        except Exception as e:
            # More detailed error reporting
            self.auto_save_manager = None
            error_msg = f"Failed to initialize auto-save - unexpected error: {str(e)}"
            print(error_msg)
            self.debug_log.emit(error_msg)
            # Still continue without auto-save rather than failing completely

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
        """Main processing loop with auto-reconnection support"""
        while not self.should_stop:
            try:
                if self._establish_connection():
                    self._process_audio_stream()
                    
                # If we reach here, either stream ended naturally or connection was lost
                if self._reconnect_requested and not self.should_stop:
                    # Force Reconnect: drop the connection and reconnect without the retry delay
                    self._reconnect_requested = False
                    self.is_reconnecting = True
                    self.cleanup()
                    self.stream_status_changed.emit("Reconnecting now...")
                    continue
                if not self.should_stop and self.auto_reconnect_enabled:
                    if self._should_attempt_reconnection():
                        if not self._attempt_reconnection():
                            break
                        continue
                    else:
                        self._emit_reconnect_stop_status()
                        break
                else:
                    break
                    
            except (ConnectionError, TimeoutError) as e:
                self.error_occurred.emit(f"Network connection error: {str(e)}")
                if not self.auto_reconnect_enabled or not self._should_attempt_reconnection():
                    if self.auto_reconnect_enabled and not self.should_stop:
                        self._emit_reconnect_stop_status()
                    break
                if not self._attempt_reconnection():
                    break
            except ffmpeg.Error as e:
                self.error_occurred.emit(f"FFmpeg error: {str(e)}")
                if not self.auto_reconnect_enabled or not self._should_attempt_reconnection():
                    if self.auto_reconnect_enabled and not self.should_stop:
                        self._emit_reconnect_stop_status()
                    break
                if not self._attempt_reconnection():
                    break
            except subprocess.CalledProcessError as e:
                self.error_occurred.emit(f"Subprocess error (exit code {e.returncode}): {str(e)}")
                if not self.auto_reconnect_enabled or not self._should_attempt_reconnection():
                    if self.auto_reconnect_enabled and not self.should_stop:
                        self._emit_reconnect_stop_status()
                    break
                if not self._attempt_reconnection():
                    break
            except (FileNotFoundError, PermissionError) as e:
                self.error_occurred.emit(f"File system error: {str(e)}")
                if not self.auto_reconnect_enabled or not self._should_attempt_reconnection():
                    if self.auto_reconnect_enabled and not self.should_stop:
                        self._emit_reconnect_stop_status()
                    break
                if not self._attempt_reconnection():
                    break
            except Exception as e:
                self.error_occurred.emit(f"Unexpected fatal error: {str(e)}")
                if not self.auto_reconnect_enabled or not self._should_attempt_reconnection():
                    if self.auto_reconnect_enabled and not self.should_stop:
                        self._emit_reconnect_stop_status()
                    break
                if not self._attempt_reconnection():
                    break
                
        self.cleanup()
        
    def _establish_connection(self):
        """Establish connection to stream and load model"""
        try:
            self._cleanup_done = False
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
            interval = self.config.get('interval', 5)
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

            # Prepare rolling buffer parameters (history + current interval)
            self._rolling_audio = np.zeros(0, dtype=np.float32)
            # include current interval + history seconds
            self._rolling_max_samples = int((interval + max(0, history_buffer_size)) * 16000)
            
            # Clean URL for streamlink compatibility
            original_url = url
            if not direct_url and url.startswith('http'):
                if 'twitch.tv/' in url:
                    channel_part = url.split('twitch.tv/')[-1]
                    channel_part = channel_part.split('/')[0].split('?')[0]
                    if channel_part:
                        url = f"twitch.tv/{channel_part}"
                        if not self.is_reconnecting:
                            self.stream_status_changed.emit(f"Cleaned URL: {original_url} -> {url}")
                    else:
                        raise ValueError(f"Invalid Twitch URL format: {original_url}")
                elif 'youtube.com' in url or 'youtu.be' in url:
                    if not self.is_reconnecting:
                        self.stream_status_changed.emit(f"Using YouTube URL: {url}")
                else:
                    if not self.is_reconnecting:
                        self.stream_status_changed.emit(f"Using full URL for other platform: {url}")
            else:
                if not self.is_reconnecting:
                    self.stream_status_changed.emit(f"Using URL as-is: {url}")
            
            # Preflight: validate the Twitch token once per session, not on every reconnect
            # (it is a blocking HTTP request with a 5 s timeout)
            try:
                if 'twitch.tv/' in url and not direct_url and not self._twitch_token_checked:
                    self._twitch_token_checked = True
                    token = self.config.get('twitch_auth_token')
                    if token:
                        self._validate_twitch_token(token)
                    else:
                        self.twitch_status_changed.emit('No Twitch token set (optional)')
            except Exception:
                # Don’t block on validation issues
                pass

            # Load model (only on first connection or if not cached)
            if not hasattr(self, 'model') or not hasattr(self, 'vad'):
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
                    # Import inside a try so failures can produce actionable backend errors.
                    try:
                        WhisperModel = import_faster_whisper().WhisperModel
                    except Exception as e:
                        faster_whisper_load_error = e
                        self.stream_status_changed.emit(f"Faster-Whisper unavailable: {e}")
                        faster_whisper_args = {}

                    # Determine device from config for faster-whisper
                    device_setting = self.config.get('device', 'auto')
                    if device_setting == 'auto':
                        # faster-whisper doesn't support MPS, so prefer CUDA then CPU
                        device = "cuda" if ctranslate2_cuda_available() else "cpu"
                    elif device_setting == 'mps':
                        # faster-whisper doesn't support MPS, fallback to CPU
                        self.stream_status_changed.emit("MPS not supported by Faster-Whisper; using CPU...")
                        device = "cpu"
                        self.device_changed.emit("cpu")
                    else:
                        device = device_setting

                    # On Windows: allow explicit CUDA testing if user requests, after best-effort path setup.
                    # Note: This is experimental and may still fail depending on local CUDA/cuDNN installs.

                    model_id = (
                        faster_whisper_args.get("model_id")
                        or faster_whisper_args.get("model_path")
                        or model_name
                    )
                    # Choose compute type appropriate to the resolved device. If a value was
                    # provided explicitly, respect it; otherwise, pick a safe default.
                    compute_type = faster_whisper_args.get("compute_type")
                    if not compute_type:
                        compute_type = get_faster_whisper_compute_type_for_device(device)
                    # Guard against incompatible combos (e.g., float16 on CPU)
                    if device == "cpu" and compute_type == "float16":
                        compute_type = get_faster_whisper_compute_type_for_device("cpu")

                    if faster_whisper_args:
                        try:
                            self.model = WhisperModel(model_id, device=device, compute_type=compute_type)
                            self.stream_status_changed.emit(f"Loaded Faster-Whisper '{model_id}' on device: {device}")
                            self.current_device = device
                            self.device_changed.emit(device)
                        except Exception as e:
                            # Graceful CPU fallback when CUDA/cuDNN libs are missing or initialization fails
                            if device == "cuda":
                                faster_whisper_load_error = e
                                self.stream_status_changed.emit("CUDA initialization failed; falling back to CPU for Faster-Whisper…")
                                cpu_compute = get_faster_whisper_compute_type_for_device('cpu')
                                try:
                                    self.model = WhisperModel(model_id, device="cpu", compute_type=cpu_compute)
                                    self.current_device = "cpu"
                                    self.stream_status_changed.emit(f"Loaded Faster-Whisper '{model_id}' on device: cpu")
                                    self.device_changed.emit("cpu")
                                except Exception as cpu_error:
                                    faster_whisper_load_error = cpu_error
                                    faster_whisper_args = {}
                            else:
                                faster_whisper_load_error = e
                                faster_whisper_args = {}
                elif whisper_cpp_args:
                    # whisper.cpp implementation with Metal acceleration (macOS only)
                    import sys
                    whisper_cpp_success = False
                    
                    if sys.platform != 'darwin':
                        self.stream_status_changed.emit("whisper.cpp with Metal acceleration only supported on macOS; falling back...")
                    else:
                        try:
                            # Try pywhispercpp first (more reliable)
                            try:
                                from pywhispercpp.model import Model as WhisperCppModel
                                model_name_cpp = whisper_cpp_args.get('model_name', model_name)
                                use_gpu = whisper_cpp_args.get('use_gpu', True)
                                
                                # pywhispercpp uses n_threads parameter, GPU is automatically used if available
                                n_threads = 4 if use_gpu else 8
                                self.model = WhisperCppModel(model_name_cpp, n_threads=n_threads)
                                self.current_device = "metal" if use_gpu else "cpu"
                                self.stream_status_changed.emit(f"Loaded pywhispercpp '{model_name_cpp}' with Metal acceleration")
                                self.device_changed.emit(self.current_device)
                                whisper_cpp_success = True
                                
                            except ImportError:
                                # Fallback to whispercpp if pywhispercpp not available
                                import whispercpp
                                model_name_cpp = whisper_cpp_args.get('model_name', model_name)
                                use_gpu = whisper_cpp_args.get('use_gpu', True)
                                
                                try:
                                    # Try different API patterns for different whisper.cpp packages
                                    if hasattr(whispercpp.Whisper, 'from_pretrained'):
                                        # Check if the from_pretrained method supports use_gpu parameter
                                        import inspect
                                        sig = inspect.signature(whispercpp.Whisper.from_pretrained)
                                        if 'use_gpu' in sig.parameters:
                                            self.model = whispercpp.Whisper.from_pretrained(model_name_cpp, use_gpu=use_gpu)
                                        else:
                                            # Fallback to simple loading without GPU parameter
                                            self.model = whispercpp.Whisper.from_pretrained(model_name_cpp)
                                            self.stream_status_changed.emit("Note: whisper.cpp GPU control not available, using default acceleration")
                                    else:
                                        # Try alternative constructor pattern
                                        self.model = whispercpp.Whisper(model_name_cpp)
                                    
                                    self.current_device = "metal" if use_gpu else "cpu"
                                    self.stream_status_changed.emit(f"Loaded whisper.cpp '{model_name_cpp}' with acceleration: {self.current_device}")
                                    self.device_changed.emit(self.current_device)
                                    whisper_cpp_success = True
                                    
                                except (TypeError, AttributeError) as e:
                                    self.stream_status_changed.emit(f"whisper.cpp API incompatibility ({e}); falling back to standard Whisper...")
                                except Exception as e:
                                    if use_gpu:
                                        try:
                                            self.stream_status_changed.emit(f"Metal acceleration failed ({e}); trying whisper.cpp CPU...")
                                            # Try CPU fallback with simpler API
                                            self.model = whispercpp.Whisper.from_pretrained(model_name_cpp)
                                            self.current_device = "cpu"
                                            self.stream_status_changed.emit(f"Loaded whisper.cpp '{model_name_cpp}' on CPU")
                                            self.device_changed.emit("cpu")
                                            whisper_cpp_success = True
                                        except Exception as e2:
                                            self.stream_status_changed.emit(f"whisper.cpp CPU fallback failed ({e2}); falling back to standard Whisper...")
                                    else:
                                        self.stream_status_changed.emit(f"whisper.cpp failed ({e}); falling back to standard Whisper...")
                        except ImportError:
                            # Provide helpful installation guidance
                            self.stream_status_changed.emit("whisper.cpp not available. To install: pip install pywhispercpp")
                            self.stream_status_changed.emit("Note: pywhispercpp provides better Metal acceleration support. Falling back to MPS/CPU...")
                    # If whisper.cpp failed, continue to standard Whisper fallback
                    if not whisper_cpp_success:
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
                        if torch.cuda.is_available():
                            device = "cuda"
                        elif hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
                            os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")
                            device = "mps"
                        else:
                            device = "cpu"
                    elif device_setting == 'cpu':
                        device = 'cpu'
                    else:
                        device = device_setting
                    # Load Whisper with automatic CPU fallback if MPS/CUDA fails
                    # Load with explicit MPS blocklist for known-problem ops (safety net remains CPU fallback)
                    try:
                        self.model = whisper.load_model(model_name, device=device)
                        self.current_device = device
                        self.whisper_model_name = model_name
                        self.stream_status_changed.emit(f"Loaded Whisper model '{model_name}' on device: {device}")
                        self.device_changed.emit(device)
                    except Exception as e:
                        if device == "mps":
                            # Enhanced MPS fallback: try whisper.cpp Metal first, then CPU
                            error_msg = str(e)
                            if "_sparse_coo_tensor_with_dims_and_tensors" in error_msg or "SparseMPS" in error_msg:
                                self.stream_status_changed.emit("MPS sparse tensor operations not supported in this PyTorch version; trying whisper.cpp Metal acceleration...")
                            else:
                                self.stream_status_changed.emit("MPS op unsupported; trying whisper.cpp Metal acceleration...")
                            
                            # Try whisper.cpp Metal as fallback for MPS failures
                            whisper_cpp_fallback_attempted = False
                            if sys.platform == 'darwin':
                                try:
                                    import whispercpp
                                    self.model = whispercpp.Whisper.from_pretrained(model_name, use_gpu=True)
                                    self.current_device = "metal"
                                    self.stream_status_changed.emit(f"Fallback successful: loaded whisper.cpp '{model_name}' with Metal acceleration")
                                    self.device_changed.emit("metal")
                                    whisper_cpp_fallback_attempted = True
                                except Exception as e2:
                                    self.stream_status_changed.emit(f"whisper.cpp Metal fallback failed ({e2}); falling back to CPU...")
                                except ImportError:
                                    self.stream_status_changed.emit("whisper.cpp not available; falling back to CPU...")
                            
                            # If whisper.cpp Metal failed or unavailable, fall back to CPU
                            if not whisper_cpp_fallback_attempted or self.current_device != "metal":
                                self.model = whisper.load_model(model_name, device="cpu")
                                self.current_device = "cpu"
                                self.whisper_model_name = model_name
                                self.stream_status_changed.emit(f"Loaded Whisper model '{model_name}' on device: cpu")
                                self.device_changed.emit("cpu")
                        elif device == "cuda":
                            self.stream_status_changed.emit("CUDA initialization failed; falling back to CPU for Whisper…")
                            self.model = whisper.load_model(model_name, device="cpu")
                            self.current_device = "cpu"
                            self.whisper_model_name = model_name
                            self.stream_status_changed.emit(f"Loaded Whisper model '{model_name}' on device: cpu")
                            self.device_changed.emit("cpu")
                        else:
                            raise
                
                self.processing_config['faster_whisper_args'] = faster_whisper_args if faster_whisper_args else None
                self.processing_config['whisper_cpp_args'] = whisper_cpp_args if whisper_cpp_args else None

                if not self.is_reconnecting:
                    self.model_loading_progress.emit(60)
                
                # Initialize VAD
                if use_vad:
                    self.vad = VAD()
                    
                if not self.is_reconnecting:
                    self.model_loading_progress.emit(80)
            
            # Open stream connection
            self.stream_status_changed.emit("Connecting to stream..." if not self.is_reconnecting else "Reestablishing stream connection...")
            proxy_config = None
            if self.config.get('proxy_enabled', False):
                proxy_config = {
                    'type': self.config.get('proxy_type', 'http'),
                    'host': self.config.get('proxy_host'),
                    'port': self.config.get('proxy_port'),
                    'username': self.config.get('proxy_username'),
                    'password': self.config.get('proxy_password')
                }
            
            self.ffmpeg_process, _ = self.open_stream_with_proxy(
                url, direct_url, preferred_quality, proxy_config
            )
            
            if not self.is_reconnecting:
                self.model_loading_progress.emit(100)
            
            first_success = not self.initial_connection_successful
            self.initial_connection_successful = True
            self.retry_policy.mark_connected()

            if self.is_reconnecting and not first_success:
                self.reconnection_success.emit()
                self.stream_status_changed.emit("Reconnected successfully - Processing audio...")
                self.reconnect_attempts = 0  # Reset counter on successful reconnection
                self.is_reconnecting = False
            else:
                self.stream_status_changed.emit("Connected - Processing audio...")
                if self.is_reconnecting:
                    self.reconnection_success.emit()
                    self.reconnect_attempts = 0
                    self.is_reconnecting = False

            # Start a new auto-save session once the run first connects, even if
            # it had to wait through offline retries first.
            if first_success and self.auto_save_manager:
                try:
                    self.auto_save_manager.start_new_session()
                except Exception as e:
                    print(f"Warning: Could not start auto-save session: {e}")
            
            return True
            
        except (ConnectionError, TimeoutError) as e:
            if self.is_reconnecting:
                self.stream_status_changed.emit(f"Reconnection attempt {self.reconnect_attempts} failed - network error: {str(e)}")
            else:
                self.error_occurred.emit(f"Network connection failed: {str(e)}")
            return False
        except ffmpeg.Error as e:
            if self.is_reconnecting:
                self.stream_status_changed.emit(f"Reconnection attempt {self.reconnect_attempts} failed - FFmpeg error: {str(e)}")
            else:
                self.error_occurred.emit(f"FFmpeg connection failed: {str(e)}")
            return False
        except subprocess.CalledProcessError as e:
            if self.is_reconnecting:
                self.stream_status_changed.emit(f"Reconnection attempt {self.reconnect_attempts} failed - subprocess error: {str(e)}")
            else:
                self.error_occurred.emit(f"Subprocess failed (exit code {e.returncode}): {str(e)}")
            return False
        except ImportError as e:
            if self.is_reconnecting:
                self.stream_status_changed.emit(f"Reconnection attempt {self.reconnect_attempts} failed - missing dependencies: {str(e)}")
            else:
                self.error_occurred.emit(f"Connection failed - missing dependencies: {str(e)}")
            return False
        except (FileNotFoundError, PermissionError) as e:
            if self.is_reconnecting:
                self.stream_status_changed.emit(f"Reconnection attempt {self.reconnect_attempts} failed - file system error: {str(e)}")
            else:
                self.error_occurred.emit(f"Connection failed - file system error: {str(e)}")
            return False
        except StreamUnavailableError as e:
            if self.is_reconnecting:
                self.stream_status_changed.emit(f"Reconnection attempt {self.reconnect_attempts} found no playable stream: {str(e)}")
            else:
                self.stream_status_changed.emit(str(e))
            return False
        except Exception as e:
            if self.is_reconnecting:
                self.stream_status_changed.emit(f"Reconnection attempt {self.reconnect_attempts} failed - unexpected error: {str(e)}")
            else:
                self.error_occurred.emit(f"Connection failed - unexpected error: {str(e)}")
            return False

    def _process_audio_streaming(self, language, use_vad, decode_options):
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
        reader = PcmReader(self.ffmpeg_process.stdout)
        step_seconds = self.config.get('stream_step_seconds', STREAM_STEP_SECONDS)
        max_line_seconds = self.config.get('stream_max_line_seconds', STREAM_MAX_LINE_SECONDS)
        step_samples = int(step_seconds * SAMPLE_RATE)
        max_backlog_samples = self.config.get('max_lag_seconds', MAX_LAG_SECONDS) * SAMPLE_RATE
        self.performance_monitor.target_interval = step_seconds
        line = []  # confirmed words not yet shown

        def emit_line():
            text = "".join(w.text for w in line).strip()
            line.clear()
            if not text:
                return
            detected = streamer.detected_language
            if self.config.get('lock_language') and not language and not self._locked_language:
                self._update_language_lock(detected, text)
                streamer.language = self._locked_language
            timestamp = datetime.now().strftime("%H:%M:%S")
            self.transcript_ready.emit(text, timestamp, "" if language else detected, "", "",
                                       streamer.last_confidence)
            if self.auto_save_manager:
                try:
                    self.auto_save_manager.add_transcript_entry(text, timestamp, "" if language else detected)
                except Exception as e:
                    self.debug_log.emit(f"Auto-save failed: {e}")

        consecutive_errors = 0
        speech_since_flush = False
        while not self.should_stop:
            try:
                chunk = reader.read_chunk(step_samples, MAX_CHUNK_SECONDS * SAMPLE_RATE, max_backlog_samples,
                                          should_stop=lambda: self.should_stop)
                if chunk is None:
                    line.extend(streamer.flush())
                    emit_line()
                    if not self.should_stop and not self._reconnect_requested:
                        self.stream_status_changed.emit("Stream ended")
                    return
                if chunk.dropped:
                    streamer.flush()
                    streamer.skip_audio(chunk.dropped / SAMPLE_RATE)
                    self.stream_status_changed.emit(
                        f"Falling behind: skipped {chunk.dropped / SAMPLE_RATE:.0f}s of audio to catch up to live"
                    )

                self.performance_monitor.start_processing()
                streamer.insert_audio(chunk.audio)
                # Judge pauses on the last second of audio (steps can be shorter than a word)
                if use_vad and hasattr(self, 'vad') and self.vad.no_speech(streamer.tail(STREAM_PAUSE_SECONDS)):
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
                consecutive_errors += 1
                if consecutive_errors >= 5:
                    self.connection_lost.emit()
                    raise RuntimeError(f"Streaming transcription failed repeatedly: {e}")
                self.stream_status_changed.emit(f"Streaming transcription error (attempt {consecutive_errors}/5): {e}")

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
        whisper_cpp_args = self.processing_config['whisper_cpp_args']
        decode_options = self.processing_config['decode_options']
        if faster_whisper_args:
            decode_options = faster_whisper_decode_options(decode_options)

        if self.config.get('streaming_mode'):
            if faster_whisper_args:
                return self._process_audio_streaming(language, use_vad, decode_options)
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
        reader = PcmReader(self.ffmpeg_process.stdout)
        interval_samples = interval * SAMPLE_RATE
        merged = self.config.get('max_merged_intervals', MAX_MERGED_INTERVALS)
        max_samples = int(max(interval, min(interval * merged, MAX_CHUNK_SECONDS)) * SAMPLE_RATE)
        max_backlog_samples = self.config.get('max_lag_seconds', MAX_LAG_SECONDS) * SAMPLE_RATE

        def record_chunk(chunk):
            self.performance_monitor.end_processing(
                len(chunk.audio) / SAMPLE_RATE, chunk.ready_time,
                chunk.backlog / SAMPLE_RATE, chunk.end / SAMPLE_RATE)
            self.performance_metrics.emit(self.performance_monitor.get_metrics_summary())

        # Main processing loop
        while not self.should_stop:
            try:
                chunk = reader.read_chunk(interval_samples, max_samples, max_backlog_samples,
                                          should_stop=lambda: self.should_stop)
                if chunk is None:
                    if not self.should_stop and not self._reconnect_requested:
                        self.stream_status_changed.emit("Stream ended")
                    return
                if chunk.dropped:
                    self.stream_status_changed.emit(
                        f"Falling behind: skipped {chunk.dropped / SAMPLE_RATE:.0f}s of audio to catch up to live"
                    )
                audio = chunk.audio

                # Mark start of processing for performance monitoring
                self.performance_monitor.start_processing()

                # Check for speech using VAD
                if use_vad and hasattr(self, 'vad') and self.vad.no_speech(audio):
                    timestamp = datetime.now().strftime("%H:%M:%S")
                    self.transcript_ready.emit("", timestamp, "", "", "", -1.0)
                    record_chunk(chunk)
                    continue
                    
                audio_buffer.append(audio)
                # Update rolling buffer for Whisper path (reduces repeated concatenations)
                try:
                    if self._rolling_audio.size == 0:
                        self._rolling_audio = audio
                    else:
                        self._rolling_audio = np.concatenate((self._rolling_audio, audio))
                    if self._rolling_audio.size > self._rolling_max_samples:
                        self._rolling_audio = self._rolling_audio[-self._rolling_max_samples:]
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
                    
                    decoded_language = "" if language else info.language
                    decoded_text = ""
                    previous_segment = ""
                    segment_scores = []
                    for segment in segments:
                        segment_scores.append((segment.end - segment.start, segment.avg_logprob))
                        if segment.text != previous_segment:
                            decoded_text += segment.text
                            previous_segment = segment.text
                    confidence = _confidence_from_logprobs(segment_scores)
                            
                    new_prefix = decoded_text
                    
                elif whisper_cpp_args:
                    # whisper.cpp transcription (pywhispercpp or whispercpp)
                    try:
                        # Check if this is pywhispercpp (returns list of segments)
                        if hasattr(self.model, 'transcribe') and hasattr(self.model, 'auto_detect_language'):
                            # pywhispercpp API
                            current_task = decode_options.get('task', 'transcribe')
                            self._debug(f"Using pywhispercpp API for Metal transcription, task: {current_task}")
                            
                            # Handle task mode for pywhispercpp
                            if current_task == 'translate':
                                # For translate mode, we want English output
                                segments = self.model.transcribe(input_audio, language='en')
                            else:
                                # For transcribe mode, auto-detect language
                                segments = self.model.transcribe(input_audio)
                            
                            decoded_text = ""
                            decoded_language = ""
                            
                            if segments:
                                # Get language from first segment if available
                                if hasattr(segments[0], 'language') and segments[0].language:
                                    decoded_language = segments[0].language
                                    self._debug(f"pywhispercpp segment language: '{decoded_language}'")
                                elif hasattr(segments[0], 'text') and current_task != 'translate':
                                    # Only auto-detect for transcribe mode; translate mode should be 'en'
                                    # Auto-detect language if not provided
                                    detected_lang = self.model.auto_detect_language(input_audio)
                                    self._debug(f"pywhispercpp auto-detect returned: {detected_lang} (type: {type(detected_lang)})")
                                    # Handle complex tuple return format: ((language, confidence), {all_languages})
                                    if isinstance(detected_lang, (tuple, list)) and len(detected_lang) >= 1:
                                        first_element = detected_lang[0]
                                        if isinstance(first_element, (tuple, list)) and len(first_element) >= 1:
                                            # Format: ((lang, confidence), {...})
                                            decoded_language = str(first_element[0]) if first_element[0] else ""
                                        else:
                                            # Format: (lang, confidence)
                                            decoded_language = str(first_element) if first_element else ""
                                    else:
                                        decoded_language = str(detected_lang) if detected_lang else ""
                                    self._debug(f"pywhispercpp processed language: '{decoded_language}'")
                                elif current_task == 'translate':
                                    # For translate mode, we need to detect original language but output is English
                                    detected_lang = self.model.auto_detect_language(input_audio)
                                    self._debug(f"pywhispercpp translate mode auto-detect: {detected_lang}")
                                    if isinstance(detected_lang, (tuple, list)) and len(detected_lang) >= 1:
                                        first_element = detected_lang[0]
                                        if isinstance(first_element, (tuple, list)) and len(first_element) >= 1:
                                            decoded_language = str(first_element[0]) if first_element[0] else ""
                                        else:
                                            decoded_language = str(first_element) if first_element else ""
                                    else:
                                        decoded_language = str(detected_lang) if detected_lang else ""
                                    self._debug(f"pywhispercpp translate detected language: '{decoded_language}'")
                                    
                                # Combine all segment texts
                                for segment in segments:
                                    if hasattr(segment, 'text'):
                                        decoded_text += segment.text
                                    else:
                                        decoded_text += str(segment)
                                        
                                # Clean up language code - ensure English is properly detected
                                original_lang = decoded_language
                                if decoded_language:
                                    # Remove brackets and quotes first
                                    decoded_language = decoded_language.strip('()[]"\'')
                                    # Handle common English language codes and variants
                                    if decoded_language.lower() in ['english', 'en', 'en-us', 'en-gb', 'en-au', 'en-ca']:
                                        decoded_language = 'en'
                                    else:
                                        decoded_language = decoded_language.lower().strip()
                                self._debug(f"pywhispercpp normalized: '{original_lang}' -> '{decoded_language}'")
                            
                            new_prefix = decoded_text
                        else:
                            # Standard whispercpp API (returns dict)
                            current_task = decode_options.get('task', 'transcribe')
                            self._debug(f"Using standard whispercpp API for Metal transcription, task: {current_task}")
                            
                            # Handle task mode for standard whispercpp
                            if current_task == 'translate':
                                # For translate mode, we want English output but need to detect original language
                                # First detect the language
                                detect_result = self.model.transcribe(input_audio)
                                original_language = detect_result.get("language", "")
                                # Then transcribe with translation to English
                                result = self.model.transcribe(input_audio, language='en')
                                decoded_text = result.get("text", "")
                                decoded_language = original_language  # Store the detected original language
                                self._debug(f"whispercpp translate mode - original language: '{original_language}'")
                            else:
                                # For transcribe mode, just transcribe in original language
                                result = self.model.transcribe(input_audio)
                                decoded_text = result.get("text", "")
                                decoded_language = result.get("language", "")
                                self._debug(f"whispercpp transcribe mode - language: '{decoded_language}'")
                            
                            # Clean up language code - ensure English is properly detected
                            original_lang = decoded_language
                            if decoded_language:
                                # Remove brackets first
                                decoded_language = decoded_language.strip('()[]')
                                # Handle common English language codes and variants
                                if decoded_language.lower() in ['english', 'en', 'en-us', 'en-gb', 'en-au', 'en-ca']:
                                    decoded_language = 'en'
                                else:
                                    decoded_language = decoded_language.lower().strip()
                            self._debug(f"whispercpp normalized: '{original_lang}' -> '{decoded_language}'")
                            
                            new_prefix = decoded_text
                    except Exception as e:
                        # If whisper.cpp fails, could attempt fallback but for now just re-raise
                        raise RuntimeError(f"whisper.cpp transcription failed: {e}")
                    
                else:
                    try:
                        result = self.model.transcribe(
                            input_audio,
                            prefix="".join(previous_text.get_all()),
                            language=language or self._locked_language,
                            without_timestamps=True,
                            **decode_options
                        )
                    except Exception as e:
                        # Auto-fallback at runtime: if on MPS and hit unsupported op, try whisper.cpp Metal then CPU
                        error_msg = str(e)
                        if (self.current_device == "mps" and 
                            ("MPS" in error_msg or "sparse" in error_msg or 
                             "aten::" in error_msg or "NotImplementedError" in str(type(e).__name__))):
                            
                            # Try whisper.cpp Metal fallback first
                            whisper_cpp_fallback_successful = False
                            if sys.platform == 'darwin':
                                try:
                                    import whispercpp
                                    self.stream_status_changed.emit("Encountered MPS op error; switching to whisper.cpp Metal acceleration…")
                                    self.model = whispercpp.Whisper.from_pretrained(self.whisper_model_name or self.config.get('model', 'small'), use_gpu=True)
                                    self.current_device = "metal"
                                    self.device_changed.emit("metal")
                                    
                                    # Retry transcription with whisper.cpp
                                    result = self.model.transcribe(input_audio)
                                    decoded_text = result.get("text", "")
                                    raw_language = result.get("language", "")
                                    
                                    # Normalize language code for Metal fallback
                                    if raw_language:
                                        # Remove brackets first
                                        clean_lang = raw_language.strip('()[]')
                                        if clean_lang.lower() in ['english', 'en', 'en-us', 'en-gb', 'en-au', 'en-ca']:
                                            decoded_language = 'en'
                                        else:
                                            decoded_language = clean_lang.lower().strip()
                                    else:
                                        decoded_language = ""
                                    
                                    new_prefix = decoded_text
                                    whisper_cpp_fallback_successful = True
                                    self.stream_status_changed.emit("Successfully switched to whisper.cpp Metal acceleration")
                                except Exception as e2:
                                    self.stream_status_changed.emit(f"whisper.cpp Metal fallback failed ({e2}); switching to CPU…")
                                except ImportError:
                                    self.stream_status_changed.emit("whisper.cpp not available; switching to CPU…")
                            
                            # If whisper.cpp Metal failed, fall back to CPU
                            if not whisper_cpp_fallback_successful:
                                self.stream_status_changed.emit("Switching Whisper to CPU…")
                                import whisper as _whisper
                                reload_name = self.whisper_model_name or self.config.get('model', 'small')
                                self.model = _whisper.load_model(reload_name, device="cpu")
                                self.current_device = "cpu"
                                self.device_changed.emit("cpu")
                                result = self.model.transcribe(
                                    input_audio,
                                    prefix="".join(previous_text.get_all()),
                                    language=language or self._locked_language,
                                    without_timestamps=True,
                                    **decode_options
                                )
                        else:
                            raise
                    
                    # Handle result format differences between standard Whisper and whisper.cpp
                    if self.current_device == "metal":  # whisper.cpp result format
                        self._debug("Processing Metal device result format")
                        raw_language = "" if language else result.get("language", "")
                        self._debug(f"Metal raw_language: '{raw_language}', language param: '{language}'")
                        
                        # Normalize language code for Metal device
                        if raw_language:
                            # Remove brackets first
                            clean_lang = raw_language.strip('()[]')
                            if clean_lang.lower() in ['english', 'en', 'en-us', 'en-gb', 'en-au', 'en-ca']:
                                decoded_language = 'en'
                            else:
                                decoded_language = clean_lang.lower().strip()
                            self._debug(f"Metal device normalized: '{raw_language}' -> '{decoded_language}'")
                        else:
                            decoded_language = ""
                            self._debug("Metal device - no language detected, setting to empty")
                        
                        decoded_text = result.get("text", "")
                        new_prefix = decoded_text  # whisper.cpp doesn't support prefix conditioning
                    else:  # Standard Whisper result format
                        decoded_language = "" if language else result.get("language", "")
                        decoded_text = result.get("text", "")
                        confidence = _confidence_from_logprobs([
                            (seg["end"] - seg["start"], seg["avg_logprob"])
                            for seg in result.get("segments", []) if "avg_logprob" in seg
                        ])
                        new_prefix = ""
                        
                        # Only process segments if they exist (standard Whisper format)
                        if "segments" in result:
                            for segment in result["segments"]:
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
                timestamp = datetime.now().strftime("%H:%M:%S")
                original_text = ""
                translated_text = ""
                
                # Check if we need dual processing (translate mode + non-English detected + dual processing enabled)
                current_task = decode_options.get('task', 'transcribe')
                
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
                self.transcript_ready.emit(decoded_text, timestamp, decoded_language, original_text,
                                           translated_text, confidence)
                
                # Record processing time for performance monitoring
                record_chunk(chunk)
                
                # Auto-save transcript if enabled
                if self.auto_save_manager and decoded_text.strip():
                    try:
                        self.auto_save_manager.add_transcript_entry(
                            decoded_text, timestamp, decoded_language
                        )
                        # Emit debug info about successful save (only occasionally to avoid spam)
                        entry_count = len(self.auto_save_manager.transcript_entries)
                        if entry_count % 10 == 1:  # Log every 10th entry
                            self.debug_log.emit(f"Auto-saved {entry_count} transcript entries")
                    except (FileNotFoundError, PermissionError) as e:
                        error_msg = f"Auto-save failed - file system error: {str(e)}"
                        print(f"Warning: {error_msg}")
                        self.debug_log.emit(error_msg)
                    except OSError as e:
                        error_msg = f"Auto-save failed - disk error: {str(e)}"
                        print(f"Warning: {error_msg}")
                        self.debug_log.emit(error_msg)
                    except Exception as e:
                        # Don't fail transcription if auto-save fails, but provide better error info
                        error_msg = f"Auto-save failed - unexpected error: {str(e)}"
                        print(f"Warning: {error_msg}")
                        self.debug_log.emit(error_msg)
                elif self.auto_save_manager is None and decoded_text.strip():
                    # Log when auto-save manager is missing but transcription is happening
                    if not hasattr(self, '_auto_save_warning_logged'):
                        self.debug_log.emit("Auto-save manager not initialized - transcripts will not be saved")
                        self._auto_save_warning_logged = True
                
            except (ValueError, MemoryError) as e:
                consecutive_errors += 1
                if consecutive_errors >= max_consecutive_errors:
                    self.connection_lost.emit()
                    raise RuntimeError(f"Audio processing failed after {max_consecutive_errors} consecutive errors: {str(e)}")
                else:
                    self.stream_status_changed.emit(f"Audio processing error (attempt {consecutive_errors}/{max_consecutive_errors}): {str(e)}")
                    time.sleep(0.5)  # Brief pause before retry
                    continue
            except (ConnectionError, TimeoutError, BrokenPipeError) as e:
                consecutive_errors += 1
                if consecutive_errors >= max_consecutive_errors:
                    self.connection_lost.emit()
                    raise RuntimeError(f"Network connection lost after {max_consecutive_errors} consecutive errors: {str(e)}")
                else:
                    self.stream_status_changed.emit(f"Network error (attempt {consecutive_errors}/{max_consecutive_errors}): {str(e)}")
                    time.sleep(0.5)  # Brief pause before retry
                    continue
            except OSError as e:
                consecutive_errors += 1
                if consecutive_errors >= max_consecutive_errors:
                    self.connection_lost.emit()
                    raise RuntimeError(f"System I/O error after {max_consecutive_errors} consecutive errors: {str(e)}")
                else:
                    self.stream_status_changed.emit(f"I/O error (attempt {consecutive_errors}/{max_consecutive_errors}): {str(e)}")
                    time.sleep(0.5)  # Brief pause before retry
                    continue
            except Exception as e:
                consecutive_errors += 1
                if consecutive_errors >= max_consecutive_errors:
                    self.connection_lost.emit()
                    raise RuntimeError(f"Connection lost after {max_consecutive_errors} consecutive errors: {str(e)}")
                else:
                    # Log the error but continue
                    self.stream_status_changed.emit(f"Unexpected processing error (attempt {consecutive_errors}/{max_consecutive_errors}): {str(e)}")
                    time.sleep(0.5)  # Brief pause before retry
                    continue
    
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
        
        # Cleanup current connection
        self.cleanup()
        
        # Wait before reconnection attempt
        waited = wait_for_retry_delay(
            delay,
            should_cancel=lambda: self.should_stop or self._reconnect_requested,
            should_stop=self.retry_policy.should_stop_after_timeout,
        )
        if self._reconnect_requested and not self.should_stop:
            self._reconnect_requested = False  # Force Reconnect skips the rest of the wait
            return True
        if self.retry_policy.should_stop_after_timeout():
            self._emit_reconnect_stop_status()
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
        self.reconnection_failed.emit(message)
    
    def open_stream_with_proxy(self, stream, direct_url, preferred_quality, proxy_config=None):
        """Open the stream's audio as PCM. Returns (ffmpeg_process, None)."""
        if direct_url:
            self.twitch_status_changed.emit("Direct URL mode: Twitch token not used")
            self._stream_audio = open_stream_audio(stream, direct_url=True, popen=_popen_hidden)
            return self._stream_audio.process, None

        proxy_url = None
        if proxy_config and proxy_config.get('host'):
            proxy_type = proxy_config.get('type', 'http').lower()
            proxy_host = proxy_config.get('host')
            proxy_port = proxy_config.get('port', 8080)
            if proxy_config.get('username') and proxy_config.get('password'):
                proxy_url = (f"{proxy_type}://{proxy_config['username']}:{proxy_config['password']}"
                             f"@{proxy_host}:{proxy_port}")
            else:
                proxy_url = f"{proxy_type}://{proxy_host}:{proxy_port}"
            self.stream_status_changed.emit(f"Using proxy: {proxy_type}://{proxy_host}:{proxy_port}")

        is_twitch_url = 'twitch.tv/' in stream.lower()
        twitch_token = self.config.get('twitch_auth_token') if is_twitch_url else None
        if not is_twitch_url:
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
        except StreamUnavailableError:
            raise
        except (ConnectionError, TimeoutError) as e:
            raise RuntimeError(f"Failed to get stream info - network error: {str(e)}") from e
        except Exception as e:
            raise RuntimeError(f"Failed to open stream: {str(e)}") from e

        self.debug_log.emit(
            f"Opened '{self._stream_audio.quality}' via Streamlink"
            f"{' (Twitch low latency)' if is_twitch_url and low_latency else ''}"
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
            # Use whisper.cpp for transcription
            try:
                # For Metal/whisper.cpp, we need to call transcribe in transcribe mode
                # to get the original language text (not translated)
                self._debug(f"Getting original text for Metal device, language: {detected_language}")
                
                # Check if this is pywhispercpp (returns list of segments)
                if hasattr(self.model, 'transcribe') and hasattr(self.model, 'auto_detect_language'):
                    # pywhispercpp API - call transcribe with language parameter to get original text
                    segments = self.model.transcribe(input_audio, language=detected_language)
                    original_text = ""
                    if segments:
                        for segment in segments:
                            if hasattr(segment, 'text'):
                                original_text += segment.text
                            else:
                                original_text += str(segment)
                    self._debug("pywhispercpp original text captured")
                else:
                    # Standard whispercpp API - call transcribe with language to avoid translation
                    result = self.model.transcribe(input_audio, language=detected_language)
                    original_text = result.get("text", "")
                    self._debug("whispercpp original text captured")
            except Exception as e:
                self._debug(f"Metal original text failed: {e}")
                # Fall back to empty if whisper.cpp fails
                original_text = ""
        elif faster_whisper_args:
            # Use faster-whisper for transcription
            segments, info = self.model.transcribe(
                input_audio, language=detected_language, **transcribe_options
            )
            
            original_text = ""
            previous_segment = ""
            for segment in segments:
                if segment.text != previous_segment:
                    original_text += segment.text
                    previous_segment = segment.text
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
            if self.ffmpeg_process and self.ffmpeg_process.poll() is None:
                self.ffmpeg_process.terminate()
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
        """Clean up processes and resources"""
        with self._cleanup_lock:
            if self._cleanup_done:
                return
            self._cleanup_done = True

        # Finalize auto-save session if this is a final cleanup (not reconnection)
        if self.auto_save_manager and not self.is_reconnecting:
            try:
                saved_file = self.auto_save_manager.finalize_session()
                if saved_file:
                    self.stream_status_changed.emit(f"Transcript saved to: {saved_file}")
            except (FileNotFoundError, PermissionError) as e:
                print(f"Warning: Could not finalize auto-save session - file system error: {e}")
            except OSError as e:
                print(f"Warning: Could not finalize auto-save session - disk error: {e}")
            except Exception as e:
                print(f"Warning: Could not finalize auto-save session - unexpected error: {e}")
        
        # Register processes with process manager
        if self.ffmpeg_process:
            self.process_manager.register_process(self.ffmpeg_process)

        # Clean up all processes using process manager
        self.process_manager.cleanup_all(force_termination=True)

        # Stop reading from Streamlink
        if self._stream_audio is not None:
            self._stream_audio.close()

        # Clear process references
        self.ffmpeg_process = None
        self._stream_audio = None
