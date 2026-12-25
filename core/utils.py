"""
Core utility functions shared across Stream Whisperer components.
Centralizes platform-specific optimizations and common functionality.
"""

import math
import subprocess
from functools import lru_cache
import sys
import os
from pathlib import Path

# Handles from os.add_dll_directory(); a directory stays on the DLL search path only
# while its handle is alive.
_dll_directory_handles = {}


def _register_dll_directory(path):
    key = os.path.normcase(os.path.abspath(path))
    if key not in _dll_directory_handles:
        _dll_directory_handles[key] = os.add_dll_directory(str(path))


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
                _register_dll_directory(torch_lib_dir)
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


def _probe_cuda_driver() -> int | None:
    """None means the driver check failed, as distinct from a valid count of zero."""
    if getattr(sys, "frozen", False):
        return None  # A frozen executable cannot run a separate Python script.
    helper = Path(__file__).with_name("cuda_probe.py")
    try:
        probe = subprocess.run(
            [sys.executable, "-I", "-S", str(helper)], stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=3,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if probe.returncode == 0:
            return max(0, int(probe.stdout))
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    return None


def _windows_gpu_count() -> int | None:
    """Inventory NVIDIA hardware without initialising CUDA in the GUI."""
    root = os.environ.get("SystemRoot")
    if not root or "CUDA_VISIBLE_DEVICES" in os.environ:
        return None  # Only the driver sees process-specific device visibility.
    smi = Path(root) / "System32" / "nvidia-smi.exe"
    if not smi.is_file():
        return None
    try:
        result = subprocess.run(
            [str(smi), "--query-gpu=index", "--format=csv,noheader,nounits"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=2, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        indices = result.stdout.splitlines()
        if result.returncode == 0 and indices and all(index.strip().isdigit() for index in indices):
            return len(indices)
    except (OSError, subprocess.TimeoutExpired):
        pass
    return None


@lru_cache(maxsize=1)
def cuda_device_count() -> int:
    """Populate the device selector without loading a native driver into Qt."""
    if sys.platform == "win32":
        count = _windows_gpu_count()
        if count is not None:
            return count
    elif not sys.platform.startswith("linux"):
        return 0
    return _probe_cuda_driver() or 0


def torch_cuda_available(torch) -> bool:
    """Avoid invoking PyTorch CUDA in-process if the Windows driver probe failed."""
    if sys.platform == "win32" and not _probe_cuda_driver():
        return False
    return torch.cuda.is_available()


def ctranslate2_cuda_available() -> bool:
    """Whether faster-whisper (CTranslate2) can see a CUDA device."""
    try:
        import_faster_whisper()  # imports ctranslate2 without torch
        import ctranslate2
        return ctranslate2.get_cuda_device_count() > 0
    except Exception:
        return False


def load_faster_whisper_model(identifier, device, compute_type=None, *, report=print, fetch=None):
    """Exercise lazy CUDA kernels once, before letting a live session use the model.

    fetch(identifier) can download the model first, where it can still be cancelled, and
    returns what to load.
    """
    from numpy import float32, zeros

    if fetch is not None:
        identifier = fetch(identifier)
    if sys.platform == "win32" and device in ("auto", "cuda"):
        # A native fault during cuInit can terminate Python before it raises an
        # exception. Test in a disposable process before touching CUDA in this one.
        devices = _probe_cuda_driver()
        if not devices:
            if device == "cuda" or devices is None:
                report("CUDA driver unavailable. Using CPU for this session.")
            device = "cpu"
    factory = import_faster_whisper().WhisperModel
    if device == "auto":
        device = "cuda" if ctranslate2_cuda_available() else "cpu"
    if device in ("mps", "metal"):
        report("Faster-Whisper does not support Metal. Using CPU.")
        device = "cpu"
    if device == "cuda":
        try:
            gpu = factory(identifier, device="cuda",
                          compute_type=compute_type or get_faster_whisper_compute_type_for_device("cuda"))
            # Loading the weights may work with just the driver. Iterating the
            # generator forces the first encode, which also needs cuBLAS/cuDNN.
            segments, _ = gpu.transcribe(
                zeros(8000, dtype=float32), language="en", beam_size=1, temperature=0,
                vad_filter=False, condition_on_previous_text=False,
            )
            next(iter(segments), None)
            return gpu, "cuda"
        except (RuntimeError, ValueError, OSError, MemoryError) as exc:
            report(f"CUDA inference failed ({exc}). Using CPU. Check the CUDA and cuDNN libraries.")
            # Never send another chunk to a CUDA instance whose first encode failed.
            compute_type = None
    if not compute_type or compute_type in ("float16", "int8_float16"):
        compute_type = get_faster_whisper_compute_type_for_device("cpu")
    return factory(identifier, device="cpu", compute_type=compute_type), "cpu"


def confidence_from_logprobs(scored_segments):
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
                    _register_dll_directory(dir_path)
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