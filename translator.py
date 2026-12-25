#!/usr/bin/env python3
"""
Real-time transcription and translation for livestreams.
Supports both OpenAI Whisper and faster-whisper implementations.
"""

import argparse
import importlib.util
import logging
import sys
import signal
from datetime import datetime
import shutil
import threading
import time

import numpy as np

# Avoid importing openai-whisper at module import time to prevent pulling numba on
# platforms where we only use faster-whisper. Whisper uses a fixed 16 kHz sample rate.
SAMPLE_RATE = 16000

# Import shared utilities
from core.utils import (
    get_optimal_compute_type,
    add_torch_lib_to_dll_search_path,
    add_windows_cuda_search_paths,
    confidence_from_logprobs,
    faster_whisper_decode_options,
    load_faster_whisper_model,
    torch_cuda_available,
)
from core.model_download import fetch_faster_whisper
from core.logging_config import close_session_logging, setup_logging, get_logger, TranscriptLogger
from core.auto_save import create_auto_save_manager
from core.config import AutoSaveConfig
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
from core.stream_source import StreamAudio, is_recording, open_stream_audio, resolve_recording
from core.audio_reader import PcmReader
from core.segmenter import PauseSegmenter
from core.whisper_options import (
    FASTER_WHISPER_MODELS, LANGUAGES, WHISPER_MODELS, decode_task, is_english_only, model_note, model_problem,
    resolve_language,
)

MAX_CONSECUTIVE_ERRORS = 5  # failed chunks in a row before the session stops (same as the GUI)


def is_openai_whisper_available():
    """Return True when the original OpenAI Whisper package is importable."""
    return importlib.util.find_spec("whisper") is not None


def is_faster_whisper_available():
    """Return True when faster-whisper is importable."""
    return importlib.util.find_spec("faster_whisper") is not None


def build_faster_whisper_args(model_name, model_path=None, device="auto", compute_type=None):
    """Build a safe faster-whisper config, preferring model IDs over stale local paths."""
    args = {"device": device or "auto"}
    if model_path:
        args["model_path"] = model_path
    else:
        args["model_id"] = model_name
    if compute_type:
        args["compute_type"] = compute_type
    return args


class RingBuffer:
    def __init__(self, size):
        self.size = size
        self.data = []
        self.full = False
        self.cur = 0

    def append(self, x):
        if self.size <= 0:
            return
        if self.full:
            self.data[self.cur] = x
            self.cur = (self.cur + 1) % self.size
        else:
            self.data.append(x)
            if len(self.data) == self.size:
                self.full = True

    def get_all(self):
        """ Get all elements in chronological order from oldest to newest. """
        all_data = []
        for i in range(len(self.data)):
            idx = (i + self.cur) % self.size
            all_data.append(self.data[idx])
        return all_data

    def has_repetition(self):
        prev = None
        for elem in self.get_all():
            if elem == prev:
                return True
            prev = elem
        return False

    def clear(self):
        self.data = []
        self.full = False
        self.cur = 0


def open_stream(stream, direct_url, preferred_quality, low_latency=True):
    """
    Start decoding the stream's audio to 16 kHz PCM.

    Returns (ffmpeg_process, stream_audio). The caller must close both after each attempt.
    """
    audio = open_stream_audio(stream, preferred_quality, direct_url=direct_url, low_latency=low_latency)
    return audio.process, audio


def show_download_progress(name):
    """Report a download on stderr: one updating line in a terminal, every 10% elsewhere."""
    live, shown = sys.stderr.isatty(), None

    def report(done, total):
        nonlocal shown
        percent = min(100, done * 100 // total) if total else 0
        step = percent if live else percent // 10
        if step == shown:
            return
        shown = step
        text = f"Downloading model {name}: {done / 1e6:,.0f} of {total / 1e6:,.0f} MB ({percent}%)"
        print(f"\r{text}" if live else text, end="" if live and percent < 100 else "\n", file=sys.stderr, flush=True)
    return report


def setup_models(model_name, faster_whisper_args=None, use_vad=True):
    """
    Set up Whisper model and VAD detector.
    
    Returns:
        tuple: (model_obj, vad_obj) where vad_obj is None if use_vad is False
    """
    logger = get_logger(__name__)
    logger.info("Loading model...")
    
    # Best-effort Windows DLL resolution for Torch lib folder
    try:
        add_torch_lib_to_dll_search_path()
    except Exception:
        pass
    try:
        add_windows_cuda_search_paths()
    except Exception:
        pass

    if faster_whisper_args:
        identifier = faster_whisper_args.get("model_id") or faster_whisper_args.get("model_path") or model_name
        model_obj, device = load_faster_whisper_model(
            identifier, faster_whisper_args.get("device", "auto"), faster_whisper_args.get("compute_type"),
            report=logger.warning,
            fetch=lambda name: fetch_faster_whisper(name, lambda: False, show_download_progress(name)),
        )
        logger.info("Loaded faster-whisper model '%s' on device: %s", identifier, device)
    else:
        if not is_openai_whisper_available():
            if not is_faster_whisper_available():
                raise ImportError(
                    "OpenAI Whisper is not installed and faster-whisper is not available. "
                    "Install one backend or pass a valid faster-whisper configuration."
                )
            logger.warning(
                "OpenAI Whisper is not installed; falling back to faster-whisper with model '%s'.",
                model_name,
            )
            return setup_models(
                model_name,
                build_faster_whisper_args(model_name, device="auto"),
                use_vad=use_vad,
            )

        import torch
        import whisper  # Import only when using the original Whisper path
        device = "cuda" if torch_cuda_available(torch) else "cpu"
        try:
            model_obj = whisper.load_model(model_name, device=device)
            logger.info(f"Loaded Whisper model '{model_name}' on device: {device}")
        except ImportError as e:
            logger.error(f"Failed to import Whisper dependencies: {e}")
            raise
        except (FileNotFoundError, OSError) as e:
            logger.error(f"Whisper model file not found or inaccessible: {e}")
            raise
        except MemoryError as e:
            logger.error(f"Insufficient memory to load Whisper model: {e}")
            raise
        except Exception as e:
            if device == 'cuda':
                logger.warning("CUDA init failed for Whisper; retrying on CPU…")
                model_obj = whisper.load_model(model_name, device='cpu')
                logger.info(f"Loaded Whisper model '{model_name}' on device: cpu")
            else:
                logger.error(f"Unexpected error loading Whisper model: {e}")
                raise
    
    vad_obj = None
    if use_vad:
        from vad import VAD
        vad_obj = VAD()
        if vad_obj.warning:
            logger.warning(vad_obj.warning)
            vad_obj = None
        else:
            logger.info("VAD (Voice Activity Detection) enabled")
    
    return model_obj, vad_obj


def handle_audio_stream(ffmpeg_process, model_obj, vad_obj, processing_config, faster_whisper_args,
                        auto_save_manager=None, *, on_audio=None, should_stop=None):
    """
    Handle audio stream processing and transcription.
    
    Args:
        ffmpeg_process: The ffmpeg process reading audio
        model_obj: Loaded Whisper model
        vad_obj: VAD detector (can be None)
        processing_config: Dict with interval, history_buffer_size, language, decode_options
        faster_whisper_args: faster-whisper configuration (can be None)
    """
    source = processing_config.get("source")
    processing_config["recording"] = resolve_recording(
        source, processing_config.get("recording", False), "media_seconds" in processing_config, should_stop)
    reader = PcmReader(ffmpeg_process.stdout, recording=processing_config["recording"],
                       stall_seconds=source.stall_seconds if isinstance(source, StreamAudio) else None)
    try:
        if not reader.wait_for_audio(should_stop):
            if reader.recording:
                raise PermanentStreamError("No audio was decoded. Check the file, link and media format.")
            return False
        if on_audio:
            on_audio()
        _decode_audio(reader, model_obj, vad_obj, processing_config, faster_whisper_args,
                      auto_save_manager, should_stop)
        return True
    finally:
        reader.close()


def _decode_audio(reader, model_obj, vad_obj, processing_config, faster_whisper_args,
                  auto_save_manager, should_stop):
    logger = get_logger(__name__)
    transcript_logger = TranscriptLogger()
    offset = processing_config.get("media_seconds", 0.0)
    
    interval = processing_config['interval']
    history_buffer_size = processing_config['history_buffer_size']
    language = processing_config['language']
    decode_options = processing_config['decode_options']
    # Optional language lock: stop auto-detecting once 3 consecutive speech chunks agree
    lock_language = processing_config.get('lock_language') and not language
    locked_language = None
    recent_languages = []
    consecutive_errors = 0
    if faster_whisper_args:
        decode_options = faster_whisper_decode_options(decode_options)

    # Initialize performance monitor
    performance_monitor = PerformanceMonitor()
    performance_monitor.target_interval = interval
    
    # Initialize buffers
    audio_buffer = RingBuffer((history_buffer_size // interval) + 1)
    previous_text = RingBuffer(history_buffer_size // interval)

    # Drain ffmpeg on a background thread; merge intervals when behind, skip to live
    # when hopelessly behind (same policy as the GUI worker)
    interval_samples = interval * SAMPLE_RATE
    max_samples = int(max(interval, min(interval * 3, 30)) * SAMPLE_RATE)
    max_backlog_samples = 30 * SAMPLE_RATE
    segmenter = PauseSegmenter(interval) if processing_config.get("cut_at_pauses", True) else None

    # Performance metrics update timer
    last_metrics_log = time.time()
    metrics_log_interval = 10.0  # Log metrics every 10 seconds

    def record_chunk(chunk):
        performance_monitor.end_processing(
            len(chunk.audio) / SAMPLE_RATE, chunk.ready_time, chunk.backlog / SAMPLE_RATE, chunk.end / SAMPLE_RATE)

    while True:
        chunk = reader.read_chunk(interval_samples, max_samples, max_backlog_samples, should_stop=should_stop,
                                  segmenter=segmenter)
        if chunk is None:
            break  # Stream ended
        processing_config["media_seconds"] = offset + chunk.end / SAMPLE_RATE
        if chunk.dropped:
            logger.warning(f"Falling behind: skipped {chunk.dropped / SAMPLE_RATE:.0f}s of audio to catch up to live")

        # Log performance metrics periodically
        current_time = time.time()
        if current_time - last_metrics_log >= metrics_log_interval:
            metrics = performance_monitor.get_metrics_summary()
            # Format time values
            current_delay = metrics['current_delay']
            avg_processing_time = metrics['average_processing_time']
            
            # Format as milliseconds if under 1 second, otherwise as seconds with 1 decimal
            if current_delay < 1.0:
                delay_str = f"{current_delay*1000:.0f}ms"
            else:
                delay_str = f"{current_delay:.1f}s"
                
            if avg_processing_time < 1.0:
                processing_str = f"{avg_processing_time*1000:.0f}ms"
            else:
                processing_str = f"{avg_processing_time:.1f}s"
            
            logger.info(f"Performance - Overall: {metrics['performance_score']}%, "
                       f"Delay: {delay_str}, "
                       f"Processing: {processing_str}, "
                       f"Queue: {metrics['queue_size']}")
            last_metrics_log = current_time

        audio = chunk.audio
        # Mark start of processing for performance monitoring
        performance_monitor.start_processing()

        try:
            if vad_obj and vad_obj.no_speech(audio):
                transcript_logger.log_transcript(datetime.now().strftime("%H:%M:%S"), "", "")
                record_chunk(chunk)
                continue
            audio_buffer.append(audio)

            # Decode the audio
            clear_buffers = False
            scores = []
            if faster_whisper_args:
                segments, info = model_obj.transcribe(audio,
                                                  language=language or locked_language,
                                                  **decode_options)

                decoded_language = f"({language or info.language})"
                segments = list(segments)
                scores = [(segment.end - segment.start, segment.avg_logprob) for segment in segments]
                decoded_text = "".join(segment.text for segment in drop_false_repeats(segments))
                new_prefix = decoded_text

            else:
                result = model_obj.transcribe(np.concatenate(audio_buffer.get_all()),
                                          prefix="".join(previous_text.get_all()),
                                          language=language or locked_language,
                                          without_timestamps=True,
                                          **decode_options)

                decoded_language = f"({language or result.get('language') or ''})"
                decoded_text = result.get("text")
                new_prefix = ""
                for segment in result["segments"]:
                    if "avg_logprob" in segment:
                        scores.append((segment["end"] - segment["start"], segment["avg_logprob"]))
                    if segment["temperature"] < 0.5 and segment["no_speech_prob"] < 0.6:
                        new_prefix += segment["text"]
                    else:
                        # Clear history if the translation is unreliable, otherwise prompting on this leads to
                        # repetition and getting stuck.
                        clear_buffers = True
        except (ConnectionError, TimeoutError):
            raise
        except Exception as exc:
            if should_stop and should_stop():
                break
            if processing_config.get("recording"):
                # Like the GUI: a finished recording must not have a silent gap in its transcript
                raise RuntimeError(f"Recording transcription interrupted: {exc}") from exc
            consecutive_errors += 1
            if consecutive_errors >= MAX_CONSECUTIVE_ERRORS:
                raise RuntimeError(f"Transcription failed {MAX_CONSECUTIVE_ERRORS} times in a row: {exc}") from exc
            logger.warning("Skipped %.0fs of audio, transcription error (%s/%s): %s",
                           len(audio) / SAMPLE_RATE, consecutive_errors, MAX_CONSECUTIVE_ERRORS, exc)
            # Start afresh, so the audio that failed isn't sent to the model again as context
            audio_buffer.clear()
            previous_text.clear()
            continue
        consecutive_errors = 0

        previous_text.append(new_prefix)

        if lock_language and locked_language is None and decoded_text.strip():
            recent_languages = (recent_languages + [decoded_language.strip("()")])[-3:]
            if len(recent_languages) == 3 and len(set(recent_languages)) == 1:
                locked_language = recent_languages[0]
                logger.info(f"Language locked to '{locked_language}' (auto-detection off for this session)")

        if clear_buffers or previous_text.has_repetition():
            audio_buffer.clear()
            previous_text.clear()
            
        timestamp_str = datetime.now().strftime("%H:%M:%S")
        transcript_logger.log_transcript(timestamp_str, decoded_language, decoded_text)
        
        # Record processing time for performance monitoring
        record_chunk(chunk)
        
        if auto_save_manager and decoded_text.strip():
            translated = decode_options.get("task") == "translate"
            try:
                auto_save_manager.add_transcript_entry(
                    decoded_text, timestamp_str, decoded_language.strip("()"), confidence_from_logprobs(scores),
                    original_text=decoded_text if not translated or decoded_language == "(en)" else "",
                    translated_text=decoded_text if translated else "",
                    start_seconds=offset + chunk.start / SAMPLE_RATE, end_seconds=offset + chunk.end / SAMPLE_RATE,
                )
            except Exception as exc:
                logger.error("Auto-save failed, retaining pending captions for retry: %s", exc)


def main(url, model="small", language=None, interval=5, history_buffer_size=0, preferred_quality="audio_only",
         use_vad=True, direct_url=False, low_latency=True, lock_language=False, cut_at_pauses=True,
         faster_whisper_args=None, auto_reconnect=True, 
         save_transcripts=False, transcript_folder="./transcripts", transcript_format="txt",
         save_logs=False, log_folder="./logs", log_level="INFO", **decode_options):

    config = AutoSaveConfig(
        save_transcripts=save_transcripts, transcript_folder=transcript_folder, transcript_format=transcript_format,
        save_logs=save_logs, log_folder=log_folder, log_level=log_level,
    )
    logger = get_logger(__name__)
    retry = OfflineRetryPolicy()
    manager = ProcessManager(timeout=5)
    saved = None
    attempts = 0
    interrupted = False
    cleaning_up = False
    failed = False
    previous_log_level = logging.getLogger().level

    def interrupt(signum, frame):
        nonlocal interrupted
        if not interrupted:
            interrupted = True
            if not cleaning_up:
                raise KeyboardInterrupt

    def audio_received():
        nonlocal attempts
        if attempts:
            logger.info("%s after %s attempts", "Reconnected" if retry.has_connected else "Connected", attempts)
        retry.mark_connected()
        attempts = 0

    def should_stop():
        return interrupted or retry.should_stop_after_timeout()

    previous = None
    if threading.current_thread() is threading.main_thread():
        previous = signal.signal(signal.SIGINT, interrupt)
    try:
        setup_logging(level=log_level, auto_save_config=config)
        if not url or not 1 <= interval <= 30 or history_buffer_size < 0:
            raise ValueError("Check the URL, interval (1–30 seconds) and non-negative history size.")
        if not shutil.which("ffmpeg"):
            raise PermanentStreamError("FFmpeg was not found. Install it and add it to PATH.")
        recording = is_recording(url, direct_url)
        if save_transcripts:
            saved = create_auto_save_manager(config)
            saved.start_new_session()
        if not faster_whisper_args and not is_openai_whisper_available() and is_faster_whisper_available():
            faster_whisper_args = build_faster_whisper_args(model)
        model_obj, vad_obj = setup_models(model, faster_whisper_args, use_vad)
        if faster_whisper_args and language and language not in model_obj.supported_languages:
            raise ValueError("This model does not support the selected language. Use a supported language code.")
        processing_config = {
            "interval": interval, "history_buffer_size": history_buffer_size, "language": language,
            "lock_language": lock_language, "decode_options": decode_options, "recording": recording,
            "cut_at_pauses": cut_at_pauses,
        }
        while not should_stop():
            source = None
            try:
                logger.info("Opening stream...")
                process, source = open_stream(url, direct_url, preferred_quality, low_latency)
                manager.register_process(process)
                processing_config["source"] = source
                received = handle_audio_stream(
                    process, model_obj, vad_obj, processing_config, faster_whisper_args,
                    saved, on_audio=audio_received, should_stop=should_stop,
                )
                if received is False:
                    raise StreamUnavailableError("No audio received")
                if processing_config["recording"]:
                    source.check_recording()
                logger.info("Recording finished" if processing_config["recording"] else "Stream ended")
            except (StreamUnavailableError, ConnectionError, TimeoutError) as exc:
                if processing_config["recording"] or not auto_reconnect:
                    raise
                logger.warning("Connection interrupted: %s", exc)
            finally:
                cleaning_up = True
                try:
                    manager.cleanup_all()
                finally:
                    if source is not None:
                        source.close()
                cleaning_up = False

            if processing_config["recording"] or not auto_reconnect or interrupted:
                break
            attempts += 1
            retry.mark_offline()
            if retry.has_connected:
                logger.info("Offline. Retry in %ss, %ss left before stopping (attempt %s).",
                            OFFLINE_RETRY_INTERVAL_SECONDS, int(retry.offline_remaining()), attempts)
            else:
                logger.info("Waiting for the channel. Retrying every %ss (attempt %s).",
                            OFFLINE_RETRY_INTERVAL_SECONDS, attempts)
            if not wait_for_retry_delay(OFFLINE_RETRY_INTERVAL_SECONDS, lambda: interrupted,
                                        should_stop=retry.should_stop_after_timeout):
                break
        if retry.should_stop_after_timeout():
            logger.warning("No audio for %s seconds after connecting. Stopping.", POST_CONNECT_OFFLINE_TIMEOUT_SECONDS)
    except KeyboardInterrupt:
        interrupted = True
        logger.info("Interrupted. Closing the session.")
    except Exception as exc:
        logger.error("Session stopped: %s", exc)
        failed = True
    finally:
        cleaning_up = True
        try:
            if saved is not None:
                try:
                    saved_file = saved.finalize_session()
                    if saved_file:
                        logger.info("Transcript saved to: %s", saved_file)
                except Exception as exc:
                    logger.error("Could not finalize the transcript: %s", exc)
                    failed = True
        finally:
            if previous is not None:
                signal.signal(signal.SIGINT, previous)
            close_session_logging()
            logging.getLogger().setLevel(previous_log_level)
    return 1 if failed else 0


def cli():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Parameters for translator.py")
    parser.add_argument('URL', type=str, help='Stream website and channel name, e.g. twitch.tv/forsen')
    parser.add_argument('--model', type=str,
                        choices=FASTER_WHISPER_MODELS,
                        default='small',
                        help='Model to be used for generating audio transcription. Smaller models are faster and use '
                             'less VRAM, but are also less accurate. .en and distil models only work on English '
                             'audio, and distil models need faster-whisper. Turbo models cannot translate.')
    parser.add_argument('--task', type=str, choices=['transcribe', 'translate'], default='translate',
                        help='Whether to transcribe the audio (keep original language) or translate to English.')
    parser.add_argument('--language', type=str, default='auto',
                        help='Language spoken in the stream. Default option is to auto detect the spoken language. '
                             'Give a name or code, such as Japanese or ja.')
    parser.add_argument('--interval', type=int, default=5,
                        help='Interval between calls to the language model in seconds.')
    parser.add_argument('--history_buffer_size', type=int, default=0,
                        help='Seconds of previous audio/text to use for conditioning the model. Set to 0 to just use '
                             'audio from the last interval. Note that this can easily lead to repetition/loops if the'
                             'chosen language/model settings do not produce good results to begin with.')
    parser.add_argument('--beam_size', type=int, default=5,
                        help='Number of beams in beam search. Set to 0 to use greedy algorithm instead.')
    parser.add_argument('--best_of', type=int, default=5,
                        help='Number of candidates when sampling with non-zero temperature.')
    parser.add_argument('--preferred_quality', type=str, default='audio_only',
                        help='Preferred stream quality option. "best" and "worst" should always be available. Type '
                             '"streamlink URL" in the console to see quality options for your URL.')
    parser.add_argument('--disable_low_latency', action='store_true',
                        help='Disable Twitch low-latency streaming (on by default; delivers audio ~5 s sooner '
                             'but can stutter on slow connections).')
    parser.add_argument('--lock_language', action='store_true',
                        help='With --language auto, stop auto-detecting once the same language is detected on '
                             '3 chunks in a row (roughly halves CPU time per chunk).')
    parser.add_argument('--disable_pause_cutting', action='store_true',
                        help='Cut the audio exactly every --interval seconds. By default each cut moves to a '
                             'natural pause between 0.6 and 1.4 times the interval, so words are not split.')
    parser.add_argument('--disable_vad', action='store_true',
                        help='Set this flag to disable additional voice activity detection by Silero VAD.')
    parser.add_argument('--direct_url', action='store_true',
                        help='Set this flag to pass the URL directly to ffmpeg. Otherwise, streamlink is used to '
                             'obtain the stream URL.')
    parser.add_argument('--use_faster_whisper', action='store_true',
                        help='Set this flag to use faster-whisper implementation instead of the original OpenAI '
                             'implementation.')
    parser.add_argument('--faster_whisper_model_path', type=str, default=None,
                        help='Optional path to a directory containing a Whisper model in the CTranslate2 format. '
                             'When omitted, faster-whisper downloads/uses the selected --model ID.')
    parser.add_argument('--faster_whisper_device', type=str, choices=['cuda', 'cpu', 'auto'], default='auto',
                        help='Set the device to run faster-whisper on.')
    parser.add_argument('--faster_whisper_compute_type', type=str, choices=['int8', 'int8_float16', 'int16', 'float16'],
                        default=get_optimal_compute_type(),
                        help='Set the quantization type for faster-whisper. See '
                             'https://opennmt.net/CTranslate2/quantization.html for more info.')
    parser.add_argument('--disable_auto_reconnect', action='store_true',
                        help='Disable automatic reconnection on stream connection failures.')
    # Accepted so existing scripts keep working; retries follow the fixed offline policy
    # (every 10 s until first connection, give up 120 s after a live stream drops).
    parser.add_argument('--max_reconnect_attempts', type=int, help=argparse.SUPPRESS)
    parser.add_argument('--reconnect_delay', type=int, help=argparse.SUPPRESS)
    parser.add_argument('--disable_exponential_backoff', action='store_true', help=argparse.SUPPRESS)
    
    # Auto-save options
    parser.add_argument('--save_transcripts', action='store_true',
                        help='Enable automatic saving of transcripts to files.')
    parser.add_argument('--transcript_folder', type=str, default='./transcripts',
                        help='Folder to save transcript files to (default: ./transcripts).')
    parser.add_argument('--transcript_format', type=str, choices=['txt', 'srt', 'json', 'csv'], default='txt',
                        help='Format for saved transcript files (default: txt).')
    parser.add_argument('--save_logs', action='store_true',
                        help='Enable automatic saving of logs to files.')
    parser.add_argument('--log_folder', type=str, default='./logs',
                        help='Folder to save log files to (default: ./logs).')
    parser.add_argument('--log_level', type=str, choices=['DEBUG', 'INFO', 'WARNING', 'ERROR'], default='INFO',
                        help='Minimum log level to save (default: INFO).')

    args = parser.parse_args().__dict__
    url = args.pop("URL").strip()
    if not url:
        parser.error("Provide a stream URL or a direct media path.")
    if not 1 <= args["interval"] <= 30:
        parser.error("--interval must be between 1 and 30 seconds")
    if args["history_buffer_size"] < 0 or args["beam_size"] < 0 or args["best_of"] < 1:
        parser.error("History size and beam size must be non-negative. --best_of must be positive.")
    language = resolve_language(args["language"])
    if language is None:
        parser.error(f"Unknown language '{args['language']}'. Use --language auto, or one of: "
                     + ", ".join(f"{code} ({name})" for code, name in sorted(LANGUAGES.items())))
    args["language"] = language
    args["use_vad"] = not args.pop("disable_vad")
    args["low_latency"] = not args.pop("disable_low_latency")
    args["cut_at_pauses"] = not args.pop("disable_pause_cutting")
    use_faster_whisper = args.pop("use_faster_whisper")
    faster_whisper_model_path = args.pop("faster_whisper_model_path")
    faster_whisper_device = args.pop("faster_whisper_device")
    faster_whisper_compute_type = args.pop("faster_whisper_compute_type")
    auto_faster_whisper = False
    if not use_faster_whisper and not is_openai_whisper_available():
        if is_faster_whisper_available():
            print("OpenAI Whisper is not installed; using faster-whisper with the selected model.")
            auto_faster_whisper = True
        else:
            print("OpenAI Whisper is not installed and faster-whisper is unavailable.")
    faster_whisper_args = build_faster_whisper_args(
        args["model"],
        model_path=faster_whisper_model_path,
        device=faster_whisper_device,
        compute_type=faster_whisper_compute_type,
    )
    
    # Handle auto-reconnection arguments
    args["auto_reconnect"] = not args.pop("disable_auto_reconnect")
    for legacy in ("max_reconnect_attempts", "reconnect_delay", "disable_exponential_backoff"):
        if args.pop(legacy):
            print(f"--{legacy} is ignored: reconnection uses a fixed 10 s retry policy.")

    using_faster_whisper = use_faster_whisper or auto_faster_whisper
    # A model folder replaces --model, so the limits of the named model don't apply to it.
    if not (using_faster_whisper and faster_whisper_model_path):
        model = args["model"]
        if not using_faster_whisper and model not in WHISPER_MODELS:
            parser.error(f"The {model} model needs faster-whisper. Add --use_faster_whisper.")
        problem = model_problem(model, args["task"], args["language"])
        if problem:
            parser.error(problem)
        note = model_note(model, args["task"])
        if note:
            print(f"Note: {note}")
        if is_english_only(model):
            args["language"] = "en"
        args["task"] = decode_task(model, args["task"], args["language"])
    if args["language"] == "auto":
        args["language"] = None

    if args['beam_size'] == 0:
        args['beam_size'] = None

    return main(url, faster_whisper_args=faster_whisper_args if (use_faster_whisper or auto_faster_whisper) else None, **args)


if __name__ == '__main__':
    sys.exit(cli())
