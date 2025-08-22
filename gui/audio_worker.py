"""
AudioWorker: QThread-based audio processing for real-time transcription.
Adapts existing translator.py logic for non-blocking GUI operation.
Enhanced with automatic reconnection capabilities.
"""

import sys
import signal
import time
from datetime import datetime
import json
import urllib.request
import urllib.error
from PySide6.QtCore import QThread, Signal, QTimer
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
    get_optimal_compute_type,
    add_torch_lib_to_dll_search_path,
    get_faster_whisper_compute_type_for_device,
    add_windows_cuda_search_paths,
)
from core.states import ConnectionState, ProcessingState, ReconnectionStrategy
from core.auto_save import create_auto_save_manager
from core.config import AutoSaveConfig
from core.performance_monitor import PerformanceMonitor
from core.process_manager import ProcessManager

try:
    from translator import RingBuffer, open_stream
    from vad import VAD
except ImportError as e:
    # Fallback for relative imports
    import translator
    import vad
    RingBuffer = translator.RingBuffer
    open_stream = translator.open_stream
    VAD = vad.VAD



class AudioWorker(QThread):
    """
    QThread worker for audio processing that runs independently of GUI thread.
    Emits signals for transcript updates and status changes.
    Enhanced with automatic reconnection capabilities.
    """
    
    # Signals for GUI communication
    transcript_ready = Signal(str, str, str, str, str)  # text, timestamp, language, original_text, translated_text
    stream_status_changed = Signal(str)  # status message
    error_occurred = Signal(str)  # error message
    model_loading_progress = Signal(int)  # progress percentage
    connection_lost = Signal()  # connection lost signal
    reconnection_attempt = Signal(int, int)  # attempt_number, max_attempts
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
        self.streamlink_process = None
        self._writer_thread = None
        self.process_manager = ProcessManager(timeout=5)  # 5 second timeout for cleanup
        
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
        self.max_reconnect_attempts = config.get('max_reconnect_attempts', 5)
        self.reconnect_delay = config.get('reconnect_delay', 10)  # seconds
        self.reconnection_strategy = (ReconnectionStrategy.EXPONENTIAL_BACKOFF 
                                    if config.get('exponential_backoff', True) 
                                    else ReconnectionStrategy.LINEAR_BACKOFF)
        
        # Reconnection tracking
        self.reconnect_attempts = 0
        self.initial_connection_successful = False
        self.is_reconnecting = False  # Legacy compatibility
        
        # Performance monitoring
        self.performance_monitor = PerformanceMonitor()
        
        # Legacy compatibility attributes
        self.exponential_backoff = config.get('exponential_backoff', True)
        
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
    
    def _set_connection_state(self, state: ConnectionState):
        """Update connection state and emit status signals"""
        self.connection_state = state
        
        # Emit appropriate signals based on state
        if state == ConnectionState.CONNECTING:
            self.stream_status_changed.emit("Connecting to stream...")
        elif state == ConnectionState.CONNECTED:
            self.stream_status_changed.emit("Connected - Processing audio")
        elif state == ConnectionState.RECONNECTING:
            self.stream_status_changed.emit(f"Reconnecting... (attempt {self.reconnect_attempts + 1}/{self.max_reconnect_attempts})")
            self.reconnection_attempt.emit(self.reconnect_attempts + 1, self.max_reconnect_attempts)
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
                if not self.should_stop and self.auto_reconnect_enabled and not self.is_reconnecting:
                    if self._should_attempt_reconnection():
                        self._attempt_reconnection()
                        continue
                    else:
                        self.reconnection_failed.emit("Maximum reconnection attempts reached")
                        break
                else:
                    break
                    
            except (ConnectionError, TimeoutError) as e:
                self.error_occurred.emit(f"Network connection error: {str(e)}")
                if not self.auto_reconnect_enabled or not self._should_attempt_reconnection():
                    break
                self._attempt_reconnection()
            except ffmpeg.Error as e:
                self.error_occurred.emit(f"FFmpeg error: {str(e)}")
                if not self.auto_reconnect_enabled or not self._should_attempt_reconnection():
                    break
                self._attempt_reconnection()
            except subprocess.CalledProcessError as e:
                self.error_occurred.emit(f"Subprocess error (exit code {e.returncode}): {str(e)}")
                if not self.auto_reconnect_enabled or not self._should_attempt_reconnection():
                    break
                self._attempt_reconnection()
            except (FileNotFoundError, PermissionError) as e:
                self.error_occurred.emit(f"File system error: {str(e)}")
                if not self.auto_reconnect_enabled or not self._should_attempt_reconnection():
                    break
                self._attempt_reconnection()
            except Exception as e:
                self.error_occurred.emit(f"Unexpected fatal error: {str(e)}")
                if not self.auto_reconnect_enabled or not self._should_attempt_reconnection():
                    break
                self._attempt_reconnection()
                
        self.cleanup()
        
    def _establish_connection(self):
        """Establish connection to stream and load model"""
        try:
            if self.is_reconnecting:
                self.stream_status_changed.emit(f"Reconnecting... (attempt {self.reconnect_attempts + 1}/{self.max_reconnect_attempts})")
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
            
            # Preflight: validate Twitch token if applicable (non-blocking-ish)
            try:
                if 'twitch.tv/' in url and not direct_url:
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

                if faster_whisper_args:
                    import torch
                    # Import inside a try so failures don't crash the process (we'll fallback to Whisper CPU)
                    try:
                        from faster_whisper import WhisperModel
                    except Exception as e:
                        self.stream_status_changed.emit(f"faster-whisper unavailable ({e}); using Whisper instead…")
                        faster_whisper_args = None

                    # Determine device from config for faster-whisper
                    device_setting = self.config.get('device', 'auto')
                    if device_setting == 'auto':
                        # faster-whisper doesn't support MPS, so prefer CUDA then CPU
                        device = "cuda" if torch.cuda.is_available() else "cpu"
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
                        except Exception:
                            # Graceful CPU fallback when CUDA/cuDNN libs are missing or initialization fails
                            if device == "cuda":
                                self.stream_status_changed.emit("CUDA initialization failed; falling back to CPU for Faster-Whisper…")
                                cpu_compute = get_faster_whisper_compute_type_for_device('cpu')
                                try:
                                    self.model = WhisperModel(model_id, device="cpu", compute_type=cpu_compute)
                                    self.current_device = "cpu"
                                    self.stream_status_changed.emit(f"Loaded Faster-Whisper '{model_id}' on device: cpu")
                                    self.device_changed.emit("cpu")
                                except Exception:
                                    # If even CPU path fails, fall back to standard Whisper
                                    faster_whisper_args = None
                            else:
                                # If it wasn't a CUDA issue but loading still failed, fall back to standard Whisper
                                faster_whisper_args = None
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
                        except ImportError as e:
                            # Provide helpful installation guidance
                            self.stream_status_changed.emit("whisper.cpp not available. To install: pip install pywhispercpp")
                            self.stream_status_changed.emit("Note: pywhispercpp provides better Metal acceleration support. Falling back to MPS/CPU...")
                    # If whisper.cpp failed, continue to standard Whisper fallback
                    if not whisper_cpp_success:
                        whisper_cpp_args = None
                if not faster_whisper_args and not whisper_cpp_args:
                    # Use standard OpenAI Whisper (if neither faster-whisper nor whisper.cpp are available/working)
                    import whisper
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
            
            self.ffmpeg_process, self.streamlink_process = self.open_stream_with_proxy(
                url, direct_url, preferred_quality, proxy_config
            )
            
            if not self.is_reconnecting:
                self.model_loading_progress.emit(100)
            
            if self.is_reconnecting:
                self.reconnection_success.emit()
                self.stream_status_changed.emit("Reconnected successfully - Processing audio...")
                self.reconnect_attempts = 0  # Reset counter on successful reconnection
                self.is_reconnecting = False
            else:
                self.stream_status_changed.emit("Connected - Processing audio...")
                self.initial_connection_successful = True
                
                # Start a new auto-save session for new connections (not reconnections)
                if self.auto_save_manager:
                    try:
                        self.auto_save_manager.start_new_session()
                    except Exception as e:
                        print(f"Warning: Could not start auto-save session: {e}")
            
            return True
            
        except (ConnectionError, TimeoutError) as e:
            if self.is_reconnecting:
                self.stream_status_changed.emit(f"Reconnection attempt {self.reconnect_attempts + 1} failed - network error: {str(e)}")
            else:
                self.error_occurred.emit(f"Network connection failed: {str(e)}")
            return False
        except ffmpeg.Error as e:
            if self.is_reconnecting:
                self.stream_status_changed.emit(f"Reconnection attempt {self.reconnect_attempts + 1} failed - FFmpeg error: {str(e)}")
            else:
                self.error_occurred.emit(f"FFmpeg connection failed: {str(e)}")
            return False
        except subprocess.CalledProcessError as e:
            if self.is_reconnecting:
                self.stream_status_changed.emit(f"Reconnection attempt {self.reconnect_attempts + 1} failed - subprocess error: {str(e)}")
            else:
                self.error_occurred.emit(f"Subprocess failed (exit code {e.returncode}): {str(e)}")
            return False
        except ImportError as e:
            if self.is_reconnecting:
                self.stream_status_changed.emit(f"Reconnection attempt {self.reconnect_attempts + 1} failed - missing dependencies: {str(e)}")
            else:
                self.error_occurred.emit(f"Connection failed - missing dependencies: {str(e)}")
            return False
        except (FileNotFoundError, PermissionError) as e:
            if self.is_reconnecting:
                self.stream_status_changed.emit(f"Reconnection attempt {self.reconnect_attempts + 1} failed - file system error: {str(e)}")
            else:
                self.error_occurred.emit(f"Connection failed - file system error: {str(e)}")
            return False
        except Exception as e:
            if self.is_reconnecting:
                self.stream_status_changed.emit(f"Reconnection attempt {self.reconnect_attempts + 1} failed - unexpected error: {str(e)}")
            else:
                self.error_occurred.emit(f"Connection failed - unexpected error: {str(e)}")
            return False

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
        
        # Set target interval for performance monitor
        self.performance_monitor.target_interval = interval
        
        n_bytes = interval * 16000 * 2  # 16kHz sample rate, 2 bytes per sample
        audio_buffer = RingBuffer((history_buffer_size // interval) + 1)
        previous_text = RingBuffer(history_buffer_size // interval)
        
        consecutive_errors = 0
        max_consecutive_errors = 5
        
        # Performance metrics update timer
        last_metrics_update = time.time()
        metrics_update_interval = 1.0  # Update metrics every second
        
        # Main processing loop
        while not self.should_stop and self.ffmpeg_process.poll() is None:
            try:
                # Update performance metrics periodically
                current_time = time.time()
                if current_time - last_metrics_update >= metrics_update_interval:
                    self.performance_metrics.emit(self.performance_monitor.get_metrics_summary())
                    last_metrics_update = current_time
                
                # Mark start of processing for performance monitoring
                self.performance_monitor.start_processing()
                
                # Read audio from ffmpeg stream
                in_bytes = self.ffmpeg_process.stdout.read(n_bytes)
                if not in_bytes:
                    # No data received - check if stream ended or connection lost
                    if self.ffmpeg_process.poll() is not None:
                        self.stream_status_changed.emit("Stream ended")
                        return
                    else:
                        consecutive_errors += 1
                        if consecutive_errors >= max_consecutive_errors:
                            raise RuntimeError("Multiple consecutive read failures - connection may be lost")
                        time.sleep(0.1)  # Brief pause before retry
                        continue

                consecutive_errors = 0  # Reset error counter on successful read
                audio = np.frombuffer(in_bytes, np.int16).flatten().astype(np.float32) / 32768.0
                
                # Record audio timestamp for backlog tracking
                self.performance_monitor.add_audio_timestamp(current_time)
                
                # Check for speech using VAD
                if use_vad and hasattr(self, 'vad') and self.vad.no_speech(audio):
                    timestamp = datetime.now().strftime("%H:%M:%S")
                    self.transcript_ready.emit("", timestamp, "", "", "")
                    # Record processing time for performance monitoring
                    self.performance_monitor.end_processing(len(in_bytes))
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
                
                if faster_whisper_args:
                    segments, info = self.model.transcribe(
                        input_audio, language=language, **decode_options
                    )
                    
                    decoded_language = "" if language else info.language
                    decoded_text = ""
                    previous_segment = ""
                    for segment in segments:
                        if segment.text != previous_segment:
                            decoded_text += segment.text
                            previous_segment = segment.text
                            
                    new_prefix = decoded_text
                    
                elif whisper_cpp_args:
                    # whisper.cpp transcription (pywhispercpp or whispercpp)
                    try:
                        # Check if this is pywhispercpp (returns list of segments)
                        if hasattr(self.model, 'transcribe') and hasattr(self.model, 'auto_detect_language'):
                            # pywhispercpp API
                            current_task = decode_options.get('task', 'transcribe')
                            print(f"🔍 DEBUG: Using pywhispercpp API for Metal transcription, task: {current_task}")
                            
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
                                    print(f"🔍 DEBUG: pywhispercpp segment language: '{decoded_language}'")
                                elif hasattr(segments[0], 'text') and current_task != 'translate':
                                    # Only auto-detect for transcribe mode; translate mode should be 'en'
                                    # Auto-detect language if not provided
                                    detected_lang = self.model.auto_detect_language(input_audio)
                                    print(f"🔍 DEBUG: pywhispercpp auto-detect returned: {detected_lang} (type: {type(detected_lang)})")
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
                                    print(f"🔍 DEBUG: pywhispercpp processed language: '{decoded_language}'")
                                elif current_task == 'translate':
                                    # For translate mode, we need to detect original language but output is English
                                    detected_lang = self.model.auto_detect_language(input_audio)
                                    print(f"🔍 DEBUG: pywhispercpp translate mode auto-detect: {detected_lang}")
                                    if isinstance(detected_lang, (tuple, list)) and len(detected_lang) >= 1:
                                        first_element = detected_lang[0]
                                        if isinstance(first_element, (tuple, list)) and len(first_element) >= 1:
                                            decoded_language = str(first_element[0]) if first_element[0] else ""
                                        else:
                                            decoded_language = str(first_element) if first_element else ""
                                    else:
                                        decoded_language = str(detected_lang) if detected_lang else ""
                                    print(f"🔍 DEBUG: pywhispercpp translate detected language: '{decoded_language}'")
                                    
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
                                print(f"🔍 DEBUG: pywhispercpp normalized: '{original_lang}' → '{decoded_language}'")
                            
                            new_prefix = decoded_text
                        else:
                            # Standard whispercpp API (returns dict)
                            current_task = decode_options.get('task', 'transcribe')
                            print(f"🔍 DEBUG: Using standard whispercpp API for Metal transcription, task: {current_task}")
                            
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
                                print(f"🔍 DEBUG: whispercpp translate mode - original: '{original_language}', translated text: '{decoded_text[:50]}...'")
                            else:
                                # For transcribe mode, just transcribe in original language
                                result = self.model.transcribe(input_audio)
                                decoded_text = result.get("text", "")
                                decoded_language = result.get("language", "")
                                print(f"🔍 DEBUG: whispercpp transcribe mode - text: '{decoded_text[:50]}...', language: '{decoded_language}'")
                            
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
                            print(f"🔍 DEBUG: whispercpp normalized: '{original_lang}' → '{decoded_language}'")
                            
                            new_prefix = decoded_text
                    except Exception as e:
                        # If whisper.cpp fails, could attempt fallback but for now just re-raise
                        raise RuntimeError(f"whisper.cpp transcription failed: {e}")
                    
                else:
                    try:
                        result = self.model.transcribe(
                            input_audio,
                            prefix="".join(previous_text.get_all()),
                            language=language,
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
                                    language=language,
                                    without_timestamps=True,
                                    **decode_options
                                )
                        else:
                            raise
                    
                    # Handle result format differences between standard Whisper and whisper.cpp
                    if self.current_device == "metal":  # whisper.cpp result format
                        print(f"🔍 DEBUG: Processing Metal device result format")
                        raw_language = "" if language else result.get("language", "")
                        print(f"🔍 DEBUG: Metal raw_language: '{raw_language}', language param: '{language}'")
                        
                        # Normalize language code for Metal device
                        if raw_language:
                            # Remove brackets first
                            clean_lang = raw_language.strip('()[]')
                            if clean_lang.lower() in ['english', 'en', 'en-us', 'en-gb', 'en-au', 'en-ca']:
                                decoded_language = 'en'
                            else:
                                decoded_language = clean_lang.lower().strip()
                            print(f"🔍 DEBUG: Metal device normalized: '{raw_language}' → '{decoded_language}'")
                        else:
                            decoded_language = ""
                            print(f"🔍 DEBUG: Metal device - no language detected, setting to empty")
                        
                        decoded_text = result.get("text", "")
                        new_prefix = decoded_text  # whisper.cpp doesn't support prefix conditioning
                    else:  # Standard Whisper result format
                        decoded_language = "" if language else result.get("language", "")
                        decoded_text = result.get("text", "")
                        new_prefix = ""
                        clear_buffers = False
                        
                        # Only process segments if they exist (standard Whisper format)
                        if "segments" in result:
                            for segment in result["segments"]:
                                if segment["temperature"] < 0.5 and segment["no_speech_prob"] < 0.6:
                                    new_prefix += segment["text"]
                                else:
                                    clear_buffers = True

                previous_text.append(new_prefix)

                # Handle repetition
                if previous_text.has_repetition():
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
                print(f"🔍 DEBUG: Final normalization input: '{decoded_language}' (device: {self.current_device})")
                if decoded_language:
                    # Remove any extra formatting or brackets first
                    decoded_language = decoded_language.strip('()[]')
                    # Handle common English language codes and variants
                    if decoded_language.lower() in ['english', 'en', 'en-us', 'en-gb', 'en-au', 'en-ca']:
                        decoded_language = 'en'
                    else:
                        # Handle other common formatting issues
                        decoded_language = decoded_language.lower().strip()
                
                # Debug logging to track language detection
                if original_lang != decoded_language:
                    print(f"🔍 DEBUG: Final normalized: '{original_lang}' → '{decoded_language}'")
                    self.debug_log.emit(f"Language normalized: '{original_lang}' → '{decoded_language}'")
                else:
                    print(f"🔍 DEBUG: No normalization needed: '{decoded_language}'")
                
                needs_dual_processing = (
                    self.enable_dual_processing and 
                    current_task == 'translate' and 
                    decoded_language and 
                    decoded_language.lower() != 'en'
                )
                
                print(f"🔍 DEBUG: Dual processing check - enabled: {self.enable_dual_processing}, task: {current_task}, language: '{decoded_language}', needs_dual: {needs_dual_processing}")
                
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
                
                print(f"🔍 DEBUG: About to emit transcript - text: '{decoded_text[:50]}...', language: '{decoded_language}', device: {self.current_device}")
                self.transcript_ready.emit(decoded_text, timestamp, decoded_language, original_text, translated_text)
                
                # Record processing time for performance monitoring
                self.performance_monitor.end_processing(len(in_bytes))
                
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
        # Allow reconnection attempts even if the first connection hasn't succeeded yet
        return (self.auto_reconnect_enabled and 
                self.reconnect_attempts < self.max_reconnect_attempts)
    
    def _attempt_reconnection(self):
        """Attempt to reconnect with exponential backoff"""
        self.is_reconnecting = True
        self.reconnect_attempts += 1
        
        # Calculate delay with exponential backoff
        if self.exponential_backoff:
            delay = self.reconnect_delay * (2 ** (self.reconnect_attempts - 1))
            delay = min(delay, 120)  # Cap at 2 minutes
        else:
            delay = self.reconnect_delay
        
        self.reconnection_attempt.emit(self.reconnect_attempts, self.max_reconnect_attempts)
        self.stream_status_changed.emit(f"Connection lost. Retrying in {delay} seconds... (attempt {self.reconnect_attempts}/{self.max_reconnect_attempts})")
        
        # Cleanup current connection
        self.cleanup()
        
        # Wait before reconnection attempt
        start_time = time.time()
        while time.time() - start_time < delay and not self.should_stop:
            time.sleep(0.1)
        
        if self.should_stop:
            return
    
    def open_stream_with_proxy(self, stream, direct_url, preferred_quality, proxy_config=None):
        """Open stream with optional proxy support - adapted from translator.py"""
        # Fixed sample rate used by Whisper paths (avoid importing whisper at module import time)
        SAMPLE_RATE = 16000
        import ffmpeg
        
        if direct_url:
            # Token cannot be applied in direct_url mode
            try:
                self.twitch_status_changed.emit("Direct URL mode: Twitch token not used")
            except Exception:
                pass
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
        
        # Configure streamlink session with proxy if provided
        session = streamlink.Streamlink()
        if proxy_config and proxy_config.get('host'):
            proxy_type = proxy_config.get('type', 'http').lower()
            proxy_host = proxy_config.get('host')
            proxy_port = proxy_config.get('port', 8080)
            proxy_username = proxy_config.get('username')
            proxy_password = proxy_config.get('password')
            
            # Build proxy URL
            if proxy_username and proxy_password:
                proxy_url = f"{proxy_type}://{proxy_username}:{proxy_password}@{proxy_host}:{proxy_port}"
            else:
                proxy_url = f"{proxy_type}://{proxy_host}:{proxy_port}"
                
            # Configure proxy for both HTTP and HTTPS
            session.set_option('http-proxy', proxy_url)
            session.set_option('https-proxy', proxy_url)
            
            self.stream_status_changed.emit(f"Using proxy: {proxy_type}://{proxy_host}:{proxy_port}")
        
        try:
            stream_options = session.streams(stream)
        except (ConnectionError, TimeoutError) as e:
            raise RuntimeError(f"Failed to get stream info - network error: {str(e)}") from e
        except subprocess.CalledProcessError as e:
            raise RuntimeError(f"Failed to get stream info - streamlink error (exit code {e.returncode}): {str(e)}") from e
        except Exception as e:
            raise RuntimeError(f"Failed to get stream info - unexpected error: {str(e)}") from e
            
        if not stream_options:
            raise RuntimeError(f"No playable streams found on this URL: {stream}")
    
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
                        # Check if ffmpeg stdin is still open before writing
                        if ffmpeg_proc.stdin and not ffmpeg_proc.stdin.closed:
                            ffmpeg_proc.stdin.write(chunk)
                        else:
                            break
                    except (BrokenPipeError, OSError, ValueError):
                        # Handle pipe errors and closed file errors gracefully
                        break
            finally:
                try:
                    if ffmpeg_proc.stdin and not ffmpeg_proc.stdin.closed:
                        ffmpeg_proc.stdin.close()
                except Exception:
                    pass
                try:
                    if streamlink_proc.stdout and not streamlink_proc.stdout.closed:
                        streamlink_proc.stdout.close()
                except Exception:
                    pass
    
        # Build streamlink command with proxy support
        cmd = ['streamlink', stream, option, "-O"]
        
        # Add proxy to streamlink command if configured
        if proxy_config and proxy_config.get('host'):
            proxy_type = proxy_config.get('type', 'http').lower()
            proxy_host = proxy_config.get('host')
            proxy_port = proxy_config.get('port', 8080)
            proxy_username = proxy_config.get('username')
            proxy_password = proxy_config.get('password')
            
            # Build proxy URL for command line
            if proxy_username and proxy_password:
                proxy_url = f"{proxy_type}://{proxy_username}:{proxy_password}@{proxy_host}:{proxy_port}"
            else:
                proxy_url = f"{proxy_type}://{proxy_host}:{proxy_port}"
                
            cmd.extend(['--http-proxy', proxy_url])
            if proxy_type in ['https']:
                cmd.extend(['--https-proxy', proxy_url])
        
        # Twitch-specific options: auth token header and ad suppression
        try:
            if 'twitch.tv/' in stream:
                # Apply user-provided token if present
                token = self.config.get('twitch_auth_token') if hasattr(self, 'config') else None
                if token:
                    cmd.append(f'--twitch-api-header=Authorization=OAuth {token}')
                    self.debug_log.emit('Applied Twitch OAuth header to Streamlink command')
                    self.twitch_status_changed.emit('Twitch token applied to Streamlink request')
                # Attempt to disable ads via Streamlink plugin
                cmd.append('--twitch-disable-ads')
                self.debug_log.emit('Enabled Streamlink --twitch-disable-ads')
                if not token:
                    self.twitch_status_changed.emit('No Twitch token set (using ad-skip filter only)')
            else:
                self.twitch_status_changed.emit('Not a Twitch URL: token not used')
        except Exception:
            # Non-fatal; proceed without twitch-specific flags
            pass

        self.debug_log.emit(f"Launching Streamlink: {' '.join(cmd[:-1])} -O")
        
        # Suppress streamlink progress output to prevent console spam
        import os
        devnull = open(os.devnull, 'w')
        streamlink_process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=devnull)
    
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
        self._writer_thread = thread
        return ffmpeg_process, streamlink_process
    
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
                print(f"🔍 DEBUG: Getting original text for Metal device, language: {detected_language}")
                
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
                    print(f"🔍 DEBUG: pywhispercpp original text: '{original_text[:50]}...'")
                else:
                    # Standard whispercpp API - call transcribe with language to avoid translation
                    result = self.model.transcribe(input_audio, language=detected_language)
                    original_text = result.get("text", "")
                    print(f"🔍 DEBUG: whispercpp original text: '{original_text[:50]}...'")
            except Exception as e:
                print(f"🔍 DEBUG: Metal original text failed: {e}")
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
        self.cleanup()
        
    def enable_auto_reconnect(self, enabled=True):
        """Enable or disable auto-reconnection"""
        self.auto_reconnect_enabled = enabled
        
    def set_reconnection_settings(self, max_attempts=5, delay=10, exponential_backoff=True):
        """Update reconnection settings"""
        self.max_reconnect_attempts = max_attempts
        self.reconnect_delay = delay
        self.exponential_backoff = exponential_backoff
        
    def force_reconnect(self):
        """Force an immediate reconnection attempt"""
        if not self.should_stop:
            self.reconnect_attempts = 0  # Reset attempt counter
            self.cleanup()
            self._attempt_reconnection()
        
    def cleanup(self):
        """Clean up processes and resources"""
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
        if self.streamlink_process:
            self.process_manager.register_process(self.streamlink_process)
            
        # Clean up all processes using process manager
        self.process_manager.cleanup_all(force_termination=True)
        
        # Clean up writer thread
        try:
            if self._writer_thread and self._writer_thread.is_alive():
                self._writer_thread.join(timeout=1.0)
        except Exception as e:
            pass
            
        # Clear process references
        self.ffmpeg_process = None
        self.streamlink_process = None
        self._writer_thread = None