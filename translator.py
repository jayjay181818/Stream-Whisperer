#!/usr/bin/env python3
"""
Real-time transcription and translation for livestreams.
Supports both OpenAI Whisper and faster-whisper implementations.
"""

import argparse
import sys
import signal
from datetime import datetime
import subprocess
import time

import ffmpeg
import numpy as np

# Avoid importing openai-whisper at module import time to prevent pulling numba on
# platforms where we only use faster-whisper. Whisper uses a fixed 16 kHz sample rate.
SAMPLE_RATE = 16000

# Import shared utilities
from core.utils import (
    get_optimal_compute_type,
    add_torch_lib_to_dll_search_path,
    get_faster_whisper_compute_type_for_device,
    add_windows_cuda_search_paths,
)
from core.logging_config import setup_logging, get_logger, TranscriptLogger
from core.auto_save import create_auto_save_manager
from core.config import AutoSaveConfig
from core.performance_monitor import PerformanceMonitor
from core.process_manager import ProcessManager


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
        for elem in self.data:
            if elem == prev:
                return True
            prev = elem
        return False

    def clear(self):
        self.data = []
        self.full = False
        self.cur = 0


def open_stream(stream, direct_url, preferred_quality):
    if direct_url:
        try:
            process = (
                ffmpeg.input(stream, loglevel="panic")
                .output("pipe:", format="s16le", acodec="pcm_s16le", ac=1, ar=SAMPLE_RATE)
                .run_async(pipe_stdout=True)
            )
        except ffmpeg.Error as e:
            raise RuntimeError(f"Failed to load audio: {e.stderr.decode()}") from e

        return process, None

    import streamlink
    import subprocess
    import threading
    stream_options = streamlink.streams(stream)
    if not stream_options:
        print("No playable streams found on this URL:", stream)
        sys.exit(0)

    option = None
    for quality in [preferred_quality, 'audio_only', 'audio_mp4a', 'audio_opus', 'best']:
        if quality in stream_options:
            option = quality
            break
    if option is None:
        # Fallback to the first available quality name (string), not a Stream object
        option = next(iter(stream_options.keys()))

    def writer(streamlink_proc, ffmpeg_proc):
        try:
            while (not streamlink_proc.poll()) and (not ffmpeg_proc.poll()):
                try:
                    chunk = streamlink_proc.stdout.read(65536)
                    if not chunk:
                        break
                    ffmpeg_proc.stdin.write(chunk)
                except (BrokenPipeError, OSError):
                    break
        finally:
            try:
                if ffmpeg_proc.stdin:
                    ffmpeg_proc.stdin.close()
            except Exception:
                pass
            try:
                if streamlink_proc.stdout:
                    streamlink_proc.stdout.close()
            except Exception:
                pass

    cmd = ['streamlink', stream, option, "-O"]
    streamlink_process = subprocess.Popen(cmd, stdout=subprocess.PIPE)

    try:
        ffmpeg_process = (
            ffmpeg.input("pipe:", loglevel="panic")
            .output("pipe:", format="s16le", acodec="pcm_s16le", ac=1, ar=SAMPLE_RATE)
            .run_async(pipe_stdin=True, pipe_stdout=True)
        )
    except ffmpeg.Error as e:
        raise RuntimeError(f"Failed to load audio: {e.stderr.decode()}") from e

    thread = threading.Thread(target=writer, args=(streamlink_process, ffmpeg_process), daemon=True)
    thread.start()
    return ffmpeg_process, streamlink_process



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
        from faster_whisper import WhisperModel
        # Resolve identifier: prefer explicit model_id, then local model_path, then selected model_name
        model_identifier = (
            faster_whisper_args.get("model_id")
            or faster_whisper_args.get("model_path")
            or model_name
        )
        device = faster_whisper_args.get("device", "auto")
        # Resolve 'auto' to a concrete device for compatibility decisions
        try:
            import torch as _torch
            device_resolved = "cuda" if (device == 'auto' and _torch.cuda.is_available()) else (device if device != 'auto' else 'cpu')
        except Exception:
            device_resolved = 'cpu' if device == 'auto' else device

        # Avoid faster-whisper CUDA on Windows (missing DLLs / unsupported). Fallback to Whisper or CPU.
        # On Windows, permit experimental CUDA by attempting to use local CUDA/cuDNN if present

        compute_type = faster_whisper_args.get("compute_type")
        if not compute_type:
            compute_type = get_faster_whisper_compute_type_for_device(device_resolved)
        if device_resolved == 'cpu' and compute_type == 'float16':
            compute_type = get_faster_whisper_compute_type_for_device('cpu')

        try:
            model_obj = WhisperModel(model_identifier, device=device_resolved, compute_type=compute_type)
            logger.info(f"Loaded faster-whisper model '{model_identifier}' on device: {device}")
        except ImportError as e:
            logger.error(f"Failed to import faster-whisper dependencies: {e}")
            raise
        except (FileNotFoundError, OSError) as e:
            logger.error(f"Model file not found or inaccessible: {e}")
            raise
        except MemoryError as e:
            logger.error(f"Insufficient memory to load model: {e}")
            raise
        except Exception as e:
            if device_resolved == 'cuda':
                cpu_compute = get_faster_whisper_compute_type_for_device('cpu')
                logger.warning("CUDA init failed for faster-whisper; retrying on CPU…")
                model_obj = WhisperModel(model_identifier, device='cpu', compute_type=cpu_compute)
                logger.info(f"Loaded faster-whisper model '{model_identifier}' on device: cpu")
            else:
                logger.error(f"Unexpected error loading faster-whisper model: {e}")
                raise
    else:
        import torch
        import whisper  # Import only when using the original Whisper path
        device = "cuda" if torch.cuda.is_available() else "cpu"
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
        logger.info("VAD (Voice Activity Detection) enabled")
    
    return model_obj, vad_obj


def handle_audio_stream(ffmpeg_process, model_obj, vad_obj, processing_config, faster_whisper_args, auto_save_manager=None):
    """
    Handle audio stream processing and transcription.
    
    Args:
        ffmpeg_process: The ffmpeg process reading audio
        model_obj: Loaded Whisper model
        vad_obj: VAD detector (can be None)
        processing_config: Dict with interval, history_buffer_size, language, decode_options
        faster_whisper_args: faster-whisper configuration (can be None)
    """
    from whisper.audio import SAMPLE_RATE
    
    logger = get_logger(__name__)
    transcript_logger = TranscriptLogger()
    
    interval = processing_config['interval']
    history_buffer_size = processing_config['history_buffer_size']
    language = processing_config['language']
    decode_options = processing_config['decode_options']
    
    # Initialize performance monitor
    performance_monitor = PerformanceMonitor()
    performance_monitor.target_interval = interval
    
    # Initialize buffers
    n_bytes = interval * SAMPLE_RATE * 2  # Factor 2 comes from reading the int16 stream as bytes
    audio_buffer = RingBuffer((history_buffer_size // interval) + 1)
    previous_text = RingBuffer(history_buffer_size // interval)
    
    consecutive_errors = 0
    max_consecutive_errors = 5
    
    # Performance metrics update timer
    last_metrics_log = time.time()
    metrics_log_interval = 10.0  # Log metrics every 10 seconds
    
    while ffmpeg_process.poll() is None:
        # Mark start of processing for performance monitoring
        performance_monitor.start_processing()
        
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
        
        # Read audio from ffmpeg stream
        in_bytes = ffmpeg_process.stdout.read(n_bytes)
        if not in_bytes:
            if ffmpeg_process.poll() is not None:
                break  # Stream ended
            else:
                consecutive_errors += 1
                if consecutive_errors >= max_consecutive_errors:
                    raise RuntimeError("Multiple consecutive read failures - connection may be lost")
                continue

        consecutive_errors = 0  # Reset on successful read
        audio = np.frombuffer(in_bytes, np.int16).flatten().astype(np.float32) / 32768.0
        
        # Record audio timestamp for backlog tracking
        performance_monitor.add_audio_timestamp(current_time)
        
        if vad_obj and vad_obj.no_speech(audio):
            transcript_logger.log_transcript(datetime.now().strftime("%H:%M:%S"), "", "")
            # Record processing time for performance monitoring
            performance_monitor.end_processing(len(in_bytes))
            continue
        audio_buffer.append(audio)

        # Decode the audio
        clear_buffers = False
        if faster_whisper_args:
            segments, info = model_obj.transcribe(audio,
                                              language=language,
                                              **decode_options)
            
            decoded_language = "" if language else "(" + info.language + ")"
            decoded_text = ""
            previous_segment = ""
            for segment in segments:
                if segment.text != previous_segment:
                    decoded_text += segment.text
                    previous_segment = segment.text
                    
            new_prefix = decoded_text
    
        else:
            result = model_obj.transcribe(np.concatenate(audio_buffer.get_all()),
                                      prefix="".join(previous_text.get_all()),
                                      language=language,
                                      without_timestamps=True,
                                      **decode_options)
            
            decoded_language = "" if language else "(" + result.get("language") + ")"
            decoded_text = result.get("text")
            new_prefix = ""
            for segment in result["segments"]:
                if segment["temperature"] < 0.5 and segment["no_speech_prob"] < 0.6:
                    new_prefix += segment["text"]
                else:
                    # Clear history if the translation is unreliable, otherwise prompting on this leads to
                    # repetition and getting stuck.
                    clear_buffers = True

        previous_text.append(new_prefix)

        if clear_buffers or previous_text.has_repetition():
            audio_buffer.clear()
            previous_text.clear()
            
        timestamp_str = datetime.now().strftime("%H:%M:%S")
        transcript_logger.log_transcript(timestamp_str, decoded_language, decoded_text)
        
        # Record processing time for performance monitoring
        performance_monitor.end_processing(len(in_bytes))
        
        # Auto-save transcript if enabled
        if auto_save_manager and decoded_text.strip():
            try:
                auto_save_manager.add_transcript_entry(
                    decoded_text, timestamp_str, decoded_language.strip("()")
                )
            except (FileNotFoundError, PermissionError) as e:
                logger.warning(f"Auto-save failed - file system error: {e}")
            except OSError as e:
                logger.warning(f"Auto-save failed - disk error: {e}")
            except Exception as e:
                logger.warning(f"Auto-save failed - unexpected error: {e}")


def calculate_reconnection_delay(attempt, base_delay, exponential_backoff):
    """
    Calculate delay for reconnection attempt.
    
    Args:
        attempt: Current attempt number (1-based)
        base_delay: Base delay in seconds
        exponential_backoff: Whether to use exponential backoff
    
    Returns:
        float: Delay in seconds, capped at 120 seconds
    """
    if exponential_backoff:
        delay = base_delay * (2 ** (attempt - 1))
        return min(delay, 120)  # Cap at 2 minutes
    else:
        return base_delay


def main(url, model="small", language=None, interval=5, history_buffer_size=0, preferred_quality="audio_only",
         use_vad=True, direct_url=False, faster_whisper_args=None, auto_reconnect=True, 
         max_reconnect_attempts=5, reconnect_delay=10, exponential_backoff=True,
         save_transcripts=False, transcript_folder="./transcripts", transcript_format="txt",
         save_logs=False, log_folder="./logs", log_level="INFO", **decode_options):

    # Initialize auto-save configuration
    auto_save_config = AutoSaveConfig(
        save_transcripts=save_transcripts,
        transcript_folder=transcript_folder,
        transcript_format=transcript_format,
        save_logs=save_logs,
        log_folder=log_folder,
        log_level=log_level
    )
    
    # Initialize logging with auto-save support
    setup_logging(auto_save_config=auto_save_config)
    logger = get_logger(__name__)
    
    # Initialize auto-save manager
    auto_save_manager = None
    if save_transcripts:
        try:
            auto_save_manager = create_auto_save_manager(auto_save_config)
            auto_save_manager.start_new_session()
            logger.info(f"Auto-save enabled: transcripts will be saved to {transcript_folder}")
        except (FileNotFoundError, PermissionError) as e:
            logger.warning(f"Could not initialize auto-save - file system error: {e}")
        except ImportError as e:
            logger.warning(f"Could not initialize auto-save - missing dependencies: {e}")
        except Exception as e:
            logger.warning(f"Could not initialize auto-save - unexpected error: {e}")
    else:
        logger.info("Auto-save disabled")
    
    # Auto-reconnection state
    reconnect_attempts = 0
    should_exit = False
    
    def handler(signum, frame):
        nonlocal should_exit
        should_exit = True
        logger.info("Received interrupt signal, shutting down...")
        sys.exit(0)
        
    signal.signal(signal.SIGINT, handler)
    
    # Load model once (cached for reconnections)
    model_obj, vad_obj = setup_models(model, faster_whisper_args, use_vad)
    
    # Prepare processing configuration
    processing_config = {
        'interval': interval,
        'history_buffer_size': history_buffer_size,
        'language': language,
        'decode_options': decode_options
    }
    
    # Main loop with auto-reconnection
    process_manager = ProcessManager(timeout=5)  # 5 second timeout for cleanup
    
    while not should_exit:
        ffmpeg_process = None
        streamlink_process = None
        
        try:
            logger.info("Opening stream...")
            ffmpeg_process, streamlink_process = open_stream(url, direct_url, preferred_quality)
            
            # Register processes with process manager
            if ffmpeg_process:
                process_manager.register_process(ffmpeg_process)
            if streamlink_process:
                process_manager.register_process(streamlink_process)
            
            if reconnect_attempts > 0:
                logger.info(f"Reconnected successfully after {reconnect_attempts} attempts")
                reconnect_attempts = 0  # Reset on successful connection
            
            try:
                # Handle audio stream processing
                handle_audio_stream(ffmpeg_process, model_obj, vad_obj, processing_config, faster_whisper_args, auto_save_manager)
                logger.info("Stream ended")
                break  # Exit main loop if stream ends naturally
                
            finally:
                # Cleanup current connection using process manager
                process_manager.cleanup_all(force_termination=True)
                
        except ffmpeg.Error as e:
            logger.error(f"FFmpeg error: {e.stderr.decode() if e.stderr else str(e)}")
            
            # Register processes with process manager for cleanup
            if ffmpeg_process:
                process_manager.register_process(ffmpeg_process)
            if streamlink_process:
                process_manager.register_process(streamlink_process)
                
            # Cleanup processes
            process_manager.cleanup_all(force_termination=True)
            
            if not auto_reconnect or should_exit:
                break
                
            if reconnect_attempts >= max_reconnect_attempts:
                logger.warning(f"Maximum reconnection attempts ({max_reconnect_attempts}) reached. Exiting.")
                break
                
            reconnect_attempts += 1
        except (ConnectionError, TimeoutError) as e:
            logger.error(f"Network connection error: {str(e)}")
            
            # Register processes with process manager for cleanup
            if ffmpeg_process:
                process_manager.register_process(ffmpeg_process)
            if streamlink_process:
                process_manager.register_process(streamlink_process)
                
            # Cleanup processes
            process_manager.cleanup_all(force_termination=True)
            
            if not auto_reconnect or should_exit:
                break
                
            if reconnect_attempts >= max_reconnect_attempts:
                logger.warning(f"Maximum reconnection attempts ({max_reconnect_attempts}) reached. Exiting.")
                break
                
            reconnect_attempts += 1
        except subprocess.CalledProcessError as e:
            logger.error(f"Subprocess error (exit code {e.returncode}): {str(e)}")
            
            # Register processes with process manager for cleanup
            if ffmpeg_process:
                process_manager.register_process(ffmpeg_process)
            if streamlink_process:
                process_manager.register_process(streamlink_process)
                
            # Cleanup processes
            process_manager.cleanup_all(force_termination=True)
            
            if not auto_reconnect or should_exit:
                break
                
            if reconnect_attempts >= max_reconnect_attempts:
                logger.warning(f"Maximum reconnection attempts ({max_reconnect_attempts}) reached. Exiting.")
                break
                
            reconnect_attempts += 1
        except (FileNotFoundError, PermissionError) as e:
            logger.error(f"File system error: {str(e)}")
            
            # Register processes with process manager for cleanup
            if ffmpeg_process:
                process_manager.register_process(ffmpeg_process)
            if streamlink_process:
                process_manager.register_process(streamlink_process)
                
            # Cleanup processes
            process_manager.cleanup_all(force_termination=True)
            
            if not auto_reconnect or should_exit:
                break
                
            if reconnect_attempts >= max_reconnect_attempts:
                logger.warning(f"Maximum reconnection attempts ({max_reconnect_attempts}) reached. Exiting.")
                break
                
            reconnect_attempts += 1
        except Exception as e:
            logger.error(f"Unexpected connection error: {str(e)}", exc_info=True)
            
            # Register processes with process manager for cleanup
            if ffmpeg_process:
                process_manager.register_process(ffmpeg_process)
            if streamlink_process:
                process_manager.register_process(streamlink_process)
                
            # Cleanup processes
            process_manager.cleanup_all(force_termination=True)
            
            if not auto_reconnect or should_exit:
                break
                
            if reconnect_attempts >= max_reconnect_attempts:
                logger.warning(f"Maximum reconnection attempts ({max_reconnect_attempts}) reached. Exiting.")
                break
                
            reconnect_attempts += 1
            
            # Calculate delay using extracted function
            delay = calculate_reconnection_delay(reconnect_attempts, reconnect_delay, exponential_backoff)
            
            logger.info(f"Attempting to reconnect in {delay} seconds... (attempt {reconnect_attempts}/{max_reconnect_attempts})")
            
            import time
            try:
                time.sleep(delay)
            except KeyboardInterrupt:
                should_exit = True
                break
    
    # Final cleanup
    process_manager.cleanup_all(force_termination=True)
    
    # Finalize auto-save session
    if auto_save_manager:
        try:
            saved_file = auto_save_manager.finalize_session()
            if saved_file:
                logger.info(f"Transcript saved to: {saved_file}")
        except (FileNotFoundError, PermissionError) as e:
            logger.warning(f"Could not finalize auto-save session - file system error: {e}")
        except OSError as e:
            logger.warning(f"Could not finalize auto-save session - disk error: {e}")
        except Exception as e:
            logger.warning(f"Could not finalize auto-save session - unexpected error: {e}")


def cli():
    parser = argparse.ArgumentParser(description="Parameters for translator.py")
    parser.add_argument('URL', type=str, help='Stream website and channel name, e.g. twitch.tv/forsen')
    parser.add_argument('--model', type=str,
                        choices=['tiny', 'tiny.en', 'small', 'small.en', 'medium', 'medium.en', 'large', 'large-v3'],
                        default='small',
                        help='Model to be used for generating audio transcription. Smaller models are faster and use '
                             'less VRAM, but are also less accurate. .en models are more accurate but only work on '
                             'English audio.')
    parser.add_argument('--task', type=str, choices=['transcribe', 'translate'], default='translate',
                        help='Whether to transcribe the audio (keep original language) or translate to English.')
    parser.add_argument('--language', type=str, default='auto',
                        help='Language spoken in the stream. Default option is to auto detect the spoken language. '
                             'See https://github.com/openai/whisper for available languages.')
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
    parser.add_argument('--disable_vad', action='store_true',
                        help='Set this flag to disable additional voice activity detection by Silero VAD.')
    parser.add_argument('--direct_url', action='store_true',
                        help='Set this flag to pass the URL directly to ffmpeg. Otherwise, streamlink is used to '
                             'obtain the stream URL.')
    parser.add_argument('--use_faster_whisper', action='store_true',
                        help='Set this flag to use faster-whisper implementation instead of the original OpenAI '
                             'implementation.')
    parser.add_argument('--faster_whisper_model_path', type=str, default='whisper-large-v3-ct2/',
                        help='Path to a directory containing a Whisper model in the CTranslate2 format.')
    parser.add_argument('--faster_whisper_device', type=str, choices=['cuda', 'cpu', 'auto'], default='cuda',
                        help='Set the device to run faster-whisper on.')
    parser.add_argument('--faster_whisper_compute_type', type=str, choices=['int8', 'int8_float16', 'int16', 'float16'],
                        default=get_optimal_compute_type(),
                        help='Set the quantization type for faster-whisper. See '
                             'https://opennmt.net/CTranslate2/quantization.html for more info.')
    parser.add_argument('--disable_auto_reconnect', action='store_true',
                        help='Disable automatic reconnection on stream connection failures.')
    parser.add_argument('--max_reconnect_attempts', type=int, default=5,
                        help='Maximum number of reconnection attempts before giving up (default: 5).')
    parser.add_argument('--reconnect_delay', type=int, default=10,
                        help='Delay in seconds between reconnection attempts (default: 10).')
    parser.add_argument('--disable_exponential_backoff', action='store_true',
                        help='Disable exponential backoff for reconnection delays.')
    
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
    url = args.pop("URL")
    args["use_vad"] = not args.pop("disable_vad")
    use_faster_whisper = args.pop("use_faster_whisper")
    faster_whisper_args = dict()
    faster_whisper_args["model_path"] = args.pop("faster_whisper_model_path")
    faster_whisper_args["device"] = args.pop("faster_whisper_device")
    faster_whisper_args["compute_type"] = args.pop("faster_whisper_compute_type")
    
    # Handle auto-reconnection arguments
    args["auto_reconnect"] = not args.pop("disable_auto_reconnect")
    args["exponential_backoff"] = not args.pop("disable_exponential_backoff")

    if args['model'].endswith('.en'):
        if args['model'] == 'large.en':
            print("English model does not have large model, please choose from {tiny.en, small.en, medium.en}")
            sys.exit(0)
        if args['language'] != 'English' and args['language'] != 'en':
            if args['language'] == 'auto':
                print("Using .en model, setting language from auto to English")
                args['language'] = 'en'
            else:
                print("English model cannot be used to detect non english language, please choose a non .en model")
                sys.exit(0)

    if args['language'] == 'auto':
        args['language'] = None

    if args['beam_size'] == 0:
        args['beam_size'] = None

    main(url, faster_whisper_args=faster_whisper_args if use_faster_whisper else None, **args)


if __name__ == '__main__':
    cli()
