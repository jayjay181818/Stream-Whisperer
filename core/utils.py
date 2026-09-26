"""
Core utility functions shared across Stream Whisperer components.
Centralizes platform-specific optimizations and common functionality.
"""

import sys
import os
from pathlib import Path

# Handles from os.add_dll_directory(); a directory stays on the DLL search path only
# while its handle is alive.
_dll_directory_handles = []


def get_optimal_compute_type():
    """
    Determine the optimal compute type for faster-whisper based on the platform.
    
    macOS doesn't support efficient float16 computation with faster-whisper,
    so we use int8 instead for better compatibility and performance.
    
    Returns:
        str: 'int8' for macOS (darwin), 'float16' for other platforms
    """
    if sys.platform == 'darwin':  # macOS
        return 'int8'
    else:
        return 'float16'


def get_platform_info():
    """
    Get platform information for debugging and optimization decisions.
    
    Returns:
        dict: Platform information including system, release, and optimizations
    """
    return {
        'system': sys.platform,
        'optimal_compute_type': get_optimal_compute_type(),
        'is_macos': sys.platform == 'darwin',
        'supports_mps': sys.platform == 'darwin'  # Metal Performance Shaders
    }


def add_torch_lib_to_dll_search_path() -> bool:
    """
    On Windows, add the Torch "lib" directory to the DLL search path so that
    dependent libraries (e.g., cuDNN, cuBLAS shipped with the Torch wheel) can be
    located by extensions such as CTranslate2/faster-whisper.

    Returns:
        bool: True if a directory was added, False otherwise
    """
    try:
        if os.name != 'nt':
            return False
        # Locate torch without importing it (importing torch costs ~1.5 s)
        import importlib.util
        spec = importlib.util.find_spec('torch')
        if spec is None or not spec.submodule_search_locations:
            return False
        torch_lib_dir = Path(list(spec.submodule_search_locations)[0]) / 'lib'
        if torch_lib_dir.exists():
            # Ensure Windows loader can resolve shipped CUDA/cuDNN DLLs. The directory is
            # removed again when the returned handle is garbage-collected, so keep it.
            try:
                _dll_directory_handles.append(os.add_dll_directory(str(torch_lib_dir)))
            except (AttributeError, FileNotFoundError):
                pass
            # cuDNN loads its sub-libraries (cudnn_ops64_9.dll, ...) with plain LoadLibrary,
            # which ignores add_dll_directory() and only searches PATH.
            path = os.environ.get('PATH', '')
            if str(torch_lib_dir) not in path.split(os.pathsep):
                os.environ['PATH'] = f"{torch_lib_dir}{os.pathsep}{path}"
            return True
    except Exception:
        # Never crash callers on best-effort setup
        return False
    return False


def get_faster_whisper_compute_type_for_device(device: str) -> str:
    """
    Pick a compatible compute_type for faster-whisper given the target device.

    CPU performs best and most compatibly with int8. For CUDA GPUs, prefer
    float16 on non-macOS platforms. macOS uses int8 (Metal not applicable here).
    """
    device = (device or '').lower()
    if device == 'cpu':
        return 'int8'
    # For CUDA or auto → use platform-optimized default
    return get_optimal_compute_type()


def import_faster_whisper():
    """
    Import and return the faster_whisper package without importing torch.

    CTranslate2 imports torch whenever it is installed, but only uses it for model
    conversion; hiding it cuts ~1.2 s from every model load. Falls back to a normal
    import if faster-whisper ever genuinely needs torch.
    """
    if 'torch' not in sys.modules:
        sys.modules['torch'] = None  # makes `import torch` raise ImportError
        try:
            import faster_whisper
            return faster_whisper
        except ImportError:
            pass
        finally:
            if 'torch' in sys.modules and sys.modules['torch'] is None:
                del sys.modules['torch']
    import faster_whisper
    return faster_whisper


def cuda_device_count() -> int:
    """
    Count CUDA devices through the NVIDIA driver API.

    Takes milliseconds, unlike importing torch or CTranslate2 (~1.5 s), so it is safe
    to call while building the UI. Returns 0 when no driver or device is present.
    """
    import ctypes
    if sys.platform == 'win32':
        names = ['nvcuda.dll']
    elif sys.platform.startswith('linux'):
        names = ['libcuda.so.1', 'libcuda.so']
    else:
        return 0
    for name in names:
        try:
            lib = ctypes.CDLL(name)
        except OSError:
            continue
        count = ctypes.c_int(0)
        if lib.cuInit(0) != 0 or lib.cuDeviceGetCount(ctypes.byref(count)) != 0:
            return 0
        return count.value
    return 0


def ctranslate2_cuda_available() -> bool:
    """Whether faster-whisper (CTranslate2) can see a CUDA device."""
    try:
        import_faster_whisper()  # imports ctranslate2 without torch
        import ctranslate2
        return ctranslate2.get_cuda_device_count() > 0
    except Exception:
        return False


def faster_whisper_decode_options(decode_options: dict) -> dict:
    """
    Adapt shared decode options for faster-whisper.

    The GUI and CLI use beam_size=None (beam 0) to mean greedy decoding, which
    OpenAI Whisper accepts but faster-whisper rejects; greedy there is beam_size=1.
    """
    options = dict(decode_options)
    if options.get('beam_size') is None:
        options['beam_size'] = 1
    return options


def add_windows_cuda_search_paths() -> list:
    """
    Best-effort: add CUDA and cuDNN bin folders to the Windows DLL search path.
    This can help libraries like CTranslate2 locate required CUDA/cuDNN DLLs.

    Returns:
        list[str]: Directories that were added.
    """
    added: list[str] = []
    if os.name != 'nt':
        return added

    def _add_dir(dir_path: Path):
        try:
            if dir_path.exists():
                try:
                    _dll_directory_handles.append(os.add_dll_directory(str(dir_path)))
                except (AttributeError, FileNotFoundError):
                    os.environ['PATH'] = f"{str(dir_path)};{os.environ.get('PATH', '')}"
                added.append(str(dir_path))
        except Exception:
            pass

    # 1) CUDA_PATH or CUDA_HOME environment vars
    for envvar in ("CUDA_PATH", "CUDA_HOME"):
        cuda_root = os.environ.get(envvar)
        if cuda_root:
            _add_dir(Path(cuda_root) / 'bin')

    # 2) Common install locations for CUDA Toolkit
    common_cuda_root = Path("C:/Program Files/NVIDIA GPU Computing Toolkit/CUDA")
    if common_cuda_root.exists():
        # Add all v*/bin directories (prefer higher versions but adding all is fine)
        try:
            for sub in sorted(common_cuda_root.glob("v*/bin"), reverse=True):
                _add_dir(sub)
        except Exception:
            pass

    # 3) Common cuDNN locations (cuDNN 9+)
    for cudnn_root in [
        Path("C:/Program Files/NVIDIA/CUDNN/bin"),
        Path("C:/Program Files/NVIDIA/CUDNN"),
    ]:
        if cudnn_root.exists():
            # Add the folder directly or any bin subfolder
            if cudnn_root.name.lower() == 'bin':
                _add_dir(cudnn_root)
            else:
                _add_dir(cudnn_root / 'bin')

    return added