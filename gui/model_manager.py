"""
ModelManager: Handles Whisper model management and switching.
Supports both OpenAI Whisper and faster-whisper implementations.
"""

import os
import sys
from pathlib import Path
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication
import importlib.util

# Add parent directory for imports
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Import shared utilities
from core.utils import get_optimal_compute_type



class ModelManager(QObject):
    """
    Manages Whisper model availability, loading, and switching.
    Handles both original OpenAI Whisper and faster-whisper implementations.
    """
    
    # Signals for model operations
    model_loading_progress = Signal(int)  # progress percentage
    model_loaded = Signal(str)  # model name
    model_error = Signal(str)  # error message
    models_detected = Signal(dict)  # available models
    
    # Standard Whisper model sizes
    WHISPER_MODELS = [
        'tiny', 'tiny.en', 'small', 'small.en', 
        'medium', 'medium.en', 'large', 'large-v3'
    ]
    
    def __init__(self):
        super().__init__()
        self.available_models = {
            'whisper': [],
            'faster_whisper': [],
            'whisper_cpp': []
        }
        self.current_model = None
        self.current_model_type = None
        
    def detect_available_models(self):
        """
        Detect which models are available for both implementations.
        Returns dict with model availability status.
        """
        detected = {
            'whisper': [],
            'faster_whisper': [],
            'whisper_cpp': []
        }
        
        # Check OpenAI Whisper models
        try:
            import whisper
            # All models are downloadable, so mark as available
            detected['whisper'] = self.WHISPER_MODELS.copy()
        except ImportError:
            pass
            
        # Check faster-whisper presence without importing it (avoids DLL load on Windows)
        if importlib.util.find_spec('faster_whisper') is not None:
            try:
                # Modern faster-whisper can auto-download standard Whisper models from HF.
                # So expose the same list as OpenAI Whisper by default.
                detected['faster_whisper'] = self.WHISPER_MODELS.copy()

                # Additionally, if the user has local CT2-converted models, include them as well.
                model_paths = [
                    'whisper-tiny-ct2/',
                    'whisper-small-ct2/',
                    'whisper-medium-ct2/',
                    'whisper-large-v2-ct2/',
                    'whisper-large-v3-ct2/'
                ]
                for model_path in model_paths:
                    if os.path.exists(model_path) and os.path.isdir(model_path):
                        model_name = model_path.replace('-ct2/', '').replace('whisper-', '')
                        if model_name not in detected['faster_whisper']:
                            detected['faster_whisper'].append(model_name)
            except Exception:
                # Any error during probing should not break the app startup
                detected['faster_whisper'] = []
        
        # Check whisper.cpp availability (Apple Silicon only)
        if sys.platform == 'darwin':
            try:
                # Try pywhispercpp first (more reliable)
                from pywhispercpp.model import Model
                detected['whisper_cpp'] = self.WHISPER_MODELS.copy()
            except ImportError:
                # Fallback to whispercpp
                if importlib.util.find_spec('whispercpp') is not None:
                    try:
                        import whispercpp
                        # Test if the API is compatible by checking basic functionality
                        if hasattr(whispercpp, 'Whisper') and hasattr(whispercpp.Whisper, 'from_pretrained'):
                            # whisper.cpp supports standard Whisper model sizes
                            detected['whisper_cpp'] = self.WHISPER_MODELS.copy()
                    except Exception:
                        # If there are any compatibility issues, don't expose whisper.cpp
                        detected['whisper_cpp'] = []
            
        self.available_models = detected
        self.models_detected.emit(detected)
        
        return detected
    
    def is_model_available(self, model_name, model_type='whisper'):
        """Check if a specific model is available"""
        return model_name in self.available_models.get(model_type, [])
    
    def get_model_info(self, model_name, model_type='whisper'):
        """Get information about a model"""
        info = {
            'name': model_name,
            'type': model_type,
            'available': self.is_model_available(model_name, model_type),
            'size': 'unknown',
            'languages': 'multilingual' if not model_name.endswith('.en') else 'english'
        }
        
        # Add size estimates (approximate)
        size_estimates = {
            'tiny': '39 MB',
            'tiny.en': '39 MB', 
            'small': '244 MB',
            'small.en': '244 MB',
            'medium': '769 MB',
            'medium.en': '769 MB',
            'large': '1550 MB',
            'large-v3': '~1550 MB'
        }
        
        info['size'] = size_estimates.get(model_name, size_estimates.get(model_name.replace('-v2', '').replace('-v3', ''), 'unknown'))
        
        return info
    
    def load_model(self, model_name, model_type='whisper', **kwargs):
        """
        Load a model for use. This doesn't actually load the model into memory,
        but prepares the configuration for the AudioWorker to use.
        """
        try:
            self.model_loading_progress.emit(10)
            
            if not self.is_model_available(model_name, model_type):
                raise ValueError(f"Model {model_name} not available for {model_type}")
            
            self.model_loading_progress.emit(30)
            
            # Validate model type
            if model_type == 'whisper':
                try:
                    import whisper
                except ImportError:
                    raise ImportError("OpenAI Whisper not installed")
                    
            elif model_type == 'faster_whisper':
                try:
                    from faster_whisper import WhisperModel  # noqa: F401
                except ImportError:
                    raise ImportError("faster-whisper not installed")
                # Do not enforce local CT2 path here. The worker will resolve either a
                # local CT2 directory or an auto-downloadable HF model id at runtime.
            
            elif model_type == 'whisper_cpp':
                try:
                    # Try pywhispercpp first
                    from pywhispercpp.model import Model  # noqa: F401
                except ImportError:
                    try:
                        import whispercpp  # noqa: F401
                        # Verify API compatibility
                        if not hasattr(whispercpp, 'Whisper') or not hasattr(whispercpp.Whisper, 'from_pretrained'):
                            raise ImportError("whisper.cpp package API incompatible")
                    except ImportError:
                        raise ImportError("whisper.cpp not installed or incompatible (try: pip install pywhispercpp)")
                # Verify this is Apple Silicon for Metal acceleration
                if sys.platform != 'darwin':
                    raise ValueError("whisper.cpp with Metal acceleration only supported on macOS")
                        
            else:
                raise ValueError(f"Unknown model type: {model_type}")
            
            self.model_loading_progress.emit(80)
            
            # Store current model info
            self.current_model = model_name
            self.current_model_type = model_type
            
            self.model_loading_progress.emit(100)
            self.model_loaded.emit(f"{model_type}:{model_name}")
            
            return True
            
        except Exception as e:
            self.model_error.emit(str(e))
            return False
    
    def get_model_config(self, model_name=None, model_type=None, device=None):
        """
        Get configuration for AudioWorker based on current or specified model.
        """
        if model_name is None:
            model_name = self.current_model
        if model_type is None:
            model_type = self.current_model_type
            
        if not model_name or not model_type:
            return None
            
        config = {
            'model': model_name,
            'model_type': model_type
        }
        
        # Check if Metal device is requested - force whisper.cpp on macOS
        if device == 'metal' and sys.platform == 'darwin':
            # Override to use whisper.cpp regardless of original model_type
            config['model_type'] = 'whisper_cpp'
            config['whisper_cpp_args'] = {
                'model_name': model_name,
                'use_gpu': True,  # Enable Metal acceleration
            }
            config['faster_whisper_args'] = None
        elif model_type == 'faster_whisper':
            # Build faster-whisper specific config
            # Prefer local CT2 path if present, otherwise use HF model id
            model_id = None
            local_candidates = [
                f"whisper-{model_name}-ct2/",
                f"{model_name}-ct2/",
                f"whisper-{model_name}/"
            ]
            for candidate in local_candidates:
                if os.path.exists(candidate) and os.path.isdir(candidate):
                    model_id = candidate
                    break
            if model_id is None:
                model_id = model_name  # Let faster-whisper auto-download

            # Do not force a compute_type here; the worker will select a
            # compatible default based on the chosen device (CPU/GPU).
            config['faster_whisper_args'] = {
                'model_id': model_id,
            }
        elif model_type == 'whisper_cpp':
            # Build whisper.cpp specific config
            config['whisper_cpp_args'] = {
                'model_name': model_name,
                'use_gpu': True,  # Enable Metal acceleration by default on macOS
            }
        else:
            config['faster_whisper_args'] = None
            
        return config
    
    def get_available_model_list(self):
        """Get formatted list of available models for UI display with OS-specific labels.

        - Windows: show Faster-Whisper only
        - macOS: prioritize whisper.cpp Metal over MPS (due to sparse tensor issues)
                 hide MPS models when whisper.cpp is available
        - Other (e.g., Linux): show both with simple labels for clarity
        """
        models = []

        # Windows → Faster only
        if sys.platform.startswith('win'):
            for model in self.available_models.get('faster_whisper', []):
                models.append(f"{model} (Faster-Whisper)")
            return models

        # macOS → prioritize working acceleration options
        if sys.platform == 'darwin':
            # whisper.cpp Metal acceleration (highest priority - working GPU acceleration)
            for model in self.available_models.get('whisper_cpp', []):
                models.append(f"{model} (Whisper.cpp - METAL ACCELERATION)")
            
            # faster-whisper CPU (reliable fallback)
            for model in self.available_models.get('faster_whisper', []):
                models.append(f"{model} (Faster - CPU)")
            
            # Only show MPS models if whisper.cpp is NOT available (fallback only)
            if not self.available_models.get('whisper_cpp', []):
                for model in self.available_models.get('whisper', []):
                    models.append(f"{model} (Whisper - MPS/CPU fallback)")
            
            return models

        # Other OS (e.g., Linux) → keep both with simple labels
        for model in self.available_models.get('whisper', []):
            models.append(f"{model} (Whisper)")
        for model in self.available_models.get('faster_whisper', []):
            models.append(f"{model} (Faster)")
        return models
    
    def parse_model_selection(self, selection_text):
        """Parse model selection from UI text.

        Handles legacy labels ' (Whisper)' / ' (Faster)' and OS-specific labels like
        ' (Whisper - RECOMMENDED GPU/MPS(Metal))', ' (Faster - FOR CPU)', 
        ' (Whisper - MPS/CPU fallback)', and ' (Faster-Whisper)'.
        """
        text_lower = selection_text.lower()
        # Detect label start generically by the first ' (' occurrence
        label_start = text_lower.find(' (whisper.cpp')
        if label_start != -1:
            return selection_text[:label_start], 'whisper_cpp'
        label_start = text_lower.find(' (whisper')
        if label_start != -1:
            return selection_text[:label_start], 'whisper'
        label_start = text_lower.find(' (faster')
        if label_start != -1:
            return selection_text[:label_start], 'faster_whisper'
        label_start = text_lower.find(' (faster-whisper)')
        if label_start != -1:
            return selection_text[:label_start], 'faster_whisper'
        # Legacy exact labels as a fallback
        if ' (Whisper)' in selection_text:
            return selection_text.replace(' (Whisper)', ''), 'whisper'
        if ' (Faster)' in selection_text:
            return selection_text.replace(' (Faster)', ''), 'faster_whisper'
        # Default to whisper if no label is present
        return selection_text, 'whisper'