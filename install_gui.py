#!/usr/bin/env python3
"""
Installation script for Stream Whisperer GUI.
Checks dependencies and provides setup guidance.
"""

import sys
import subprocess
import os
from importlib.util import find_spec
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent
REQUIREMENTS = PROJECT_DIR / "requirements.txt"
GUI_REQUIREMENTS = PROJECT_DIR / "requirements-gui.txt"

def check_python_version():
    """Check if Python version is compatible"""
    if sys.version_info < (3, 10):
        print("❌ Python 3.10 or higher required")
        print(f"Current version: {sys.version}")
        return False
    print(f"✓ Python {sys.version_info.major}.{sys.version_info.minor} is compatible")
    return True

def check_virtual_environment():
    """Check if running in virtual environment"""
    if hasattr(sys, 'real_prefix') or (hasattr(sys, 'base_prefix') and sys.base_prefix != sys.prefix):
        print("✓ Running in virtual environment")
        return True
    else:
        print("⚠️  Not running in virtual environment")
        print("It's recommended to use a virtual environment:")
        print("  python -m venv .venv")
        print("  source .venv/bin/activate  # On Windows: .venv\\Scripts\\activate")
        return False

def check_dependencies():
    """Check if required dependencies are installed"""
    dependencies = {
        'PySide6': 'GUI framework',
        'numpy': 'Numerical processing',
        'torch': 'PyTorch for AI models',
        # Whisper is optional on Windows now (Faster-Whisper primary). Import lazily elsewhere.
        'streamlink': 'Stream extraction',
        'ffmpeg': 'Audio processing'
    }
    
    missing = []
    
    for dep, description in dependencies.items():
        # Look the package up without importing it: Windows can't replace a loaded PyTorch.
        if find_spec(dep) is not None:
            print(f"✓ {dep} ({description})")
        else:
            print(f"❌ {dep} ({description}) - Not installed")
            missing.append(dep)
    
    return missing

def check_system_requirements():
    """Check system requirements"""
    print("\n🔧 System Requirements Check:")
    
    # Check ffmpeg
    try:
        subprocess.run(['ffmpeg', '-version'], capture_output=True, check=True)
        print("✓ FFmpeg is installed")
    except (subprocess.CalledProcessError, FileNotFoundError):
        print("❌ FFmpeg not found")
        print("Please install FFmpeg: https://ffmpeg.org/download.html")
        return False
    
    # Check CUDA (optional)
    try:
        subprocess.run(['nvcc', '--version'], capture_output=True, check=True)
        print("✓ CUDA is installed (GPU acceleration available)")
    except (subprocess.CalledProcessError, FileNotFoundError):
        print("⚠️  CUDA not found (CPU-only mode)")
        print("For GPU acceleration, install CUDA: https://developer.nvidia.com/cuda-downloads")
    
    return True


def detect_nvidia_gpu() -> bool:
    """Best-effort detection of an NVIDIA GPU on the system.

    Returns True if nvidia-smi is present and reports a GPU, otherwise False.
    Works cross-platform where NVIDIA tools are on PATH.
    """
    try:
        proc = subprocess.run(["nvidia-smi", "-L"], capture_output=True, text=True)
        if proc.returncode == 0 and "GPU" in (proc.stdout or ""):
            return True
    except FileNotFoundError:
        pass
    # Fallback light heuristic: CUDA toolkit path or env var may be set
    return bool(os.environ.get("CUDA_PATH") or os.environ.get("CUDA_HOME"))


def detect_apple_silicon() -> bool:
    """Detect if running on Apple Silicon (M1/M2/M3/M4) for Metal acceleration.
    
    Returns True if on macOS with Apple Silicon, otherwise False.
    """
    if sys.platform != 'darwin':
        return False
    
    try:
        # Check if running on Apple Silicon
        proc = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], 
                             capture_output=True, text=True)
        if proc.returncode == 0:
            cpu_info = proc.stdout.strip().lower()
            # Apple Silicon CPUs will have "apple" in the brand string
            return "apple" in cpu_info
    except FileNotFoundError:
        pass
    
    # Fallback: check architecture
    try:
        proc = subprocess.run(["uname", "-m"], capture_output=True, text=True)
        if proc.returncode == 0:
            arch = proc.stdout.strip()
            return arch == "arm64"
    except FileNotFoundError:
        pass
    
    return False


def get_torch_cuda_index_url() -> str:
    """Return the recommended PyTorch CUDA wheel index URL (CUDA 12.8).

    Adjust here if a future CUDA version becomes the default for the project.
    """
    return "https://download.pytorch.org/whl/cu128"


def run_pip(*args: str) -> bool:
    """Run pip with given args using current Python exec. Returns True on success."""
    cmd = [sys.executable, "-m", "pip", *args]
    try:
        print("$", " ".join(cmd))
        subprocess.check_call(cmd)
        return True
    except subprocess.CalledProcessError as e:
        print(f"❌ pip failed: {e}")
        return False


def run_check(code: str) -> bool:
    """Run a short check in a new interpreter, which sees the packages just installed."""
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                            encoding="utf-8", errors="replace", cwd=PROJECT_DIR)
    if result.returncode != 0:
        lines = (result.stderr or "").strip().splitlines()
        print(f"❌ Check failed: {lines[-1] if lines else 'no error message'}")
        return False
    return True


def torch_requirement() -> str:
    """Return the PyTorch line from requirements.txt."""
    for line in REQUIREMENTS.read_text(encoding="utf-8").splitlines():
        if line.startswith("torch") and not line.startswith(("torchvision", "torchaudio")):
            return line.split("#")[0].strip()
    raise ValueError(f"{REQUIREMENTS.name} has no torch line")


def install_metal_acceleration() -> bool:
    """Install pywhispercpp for Metal acceleration on Apple Silicon."""
    print("\n🚀 Installing Metal acceleration (pywhispercpp)...")
    if not run_pip("install", "--upgrade", "pywhispercpp"):
        print("❌ Failed to install pywhispercpp")
        print("   Check your internet connection and that the right virtual environment is active")
        return False
    return run_check("from pywhispercpp.model import Model")


def install_packages(acceleration: str) -> list[str]:
    """Install everything for 'cpu', 'cuda' or 'metal' and return the steps that failed.

    PyTorch goes first so that requirements-gui.txt has the last word on every version.
    """
    failures = []
    torch = torch_requirement()

    if acceleration == "cuda":
        print("\n⚡ Installing PyTorch (CUDA, cu128)…")
        if not run_pip("install", "--upgrade", "--force-reinstall", torch, "torchvision",
                       "--index-url", get_torch_cuda_index_url()):
            failures.append("PyTorch with CUDA support")
            print("⚠️  CUDA build install failed. Falling back to CPU-only PyTorch.")
    if acceleration != "cuda" or failures:
        print("\n🖥️  Installing PyTorch (CPU-only)…")
        if not run_pip("install", "--upgrade", "--force-reinstall", torch):
            failures.append("PyTorch")

    print("\n📦 Installing the versions listed in requirements-gui.txt…")
    if not run_pip("install", "-r", str(GUI_REQUIREMENTS)):
        failures.append("Packages from requirements-gui.txt")

    print("\n🧪 Checking the installed packages…")
    if not run_check("import PySide6.QtWidgets, numpy, torch, ffmpeg, streamlink, faster_whisper"):
        failures.append("Loading the installed packages")
    if acceleration == "cuda" and not failures:
        if not run_check("import torch; assert torch.cuda.is_available(), 'PyTorch cannot use the GPU'"):
            failures.append("CUDA check (PyTorch cannot use the GPU)")
    if acceleration == "metal" and not install_metal_acceleration():
        failures.append("Metal acceleration (pywhispercpp)")
    return failures


def ask(prompt: str) -> str:
    """Read an answer. Ctrl+C and a closed input both cancel the installation."""
    try:
        return input(prompt).strip().lower()
    except EOFError:
        # Windows can report Ctrl+C at a prompt as end of input.
        raise KeyboardInterrupt from None


def create_desktop_shortcut():
    """Create desktop shortcut (Linux/macOS)"""
    try:
        current_dir = os.path.abspath(os.path.dirname(__file__))
        script_path = os.path.join(current_dir, 'gui_translator.py')
        
        if sys.platform.startswith('linux'):
            desktop_file = f"""[Desktop Entry]
        Name=Stream Whisperer
Comment=Real-time stream transcription and translation
Exec=python {script_path}
Icon=applications-multimedia
Terminal=false
Type=Application
Categories=AudioVideo;Audio;
"""
            
            desktop_path = os.path.expanduser('~/Desktop/stream-whisperer.desktop')
            with open(desktop_path, 'w') as f:
                f.write(desktop_file)
            os.chmod(desktop_path, 0o755)
            print(f"✓ Desktop shortcut created: {desktop_path}")
            
        elif sys.platform == 'darwin':  # macOS
            print("ℹ️  On macOS, add to dock by running: python gui_translator.py")
            
    except Exception as e:
        print(f"⚠️  Could not create desktop shortcut: {e}")

def install() -> int:
    """Check the system, install the packages and return the exit code"""
    print("Stream Whisperer GUI - Installation Check")
    print("=" * 50)
    
    # Check Python version
    if not check_python_version():
        sys.exit(1)
    
    # Check virtual environment
    venv_ok = check_virtual_environment()
    
    # Check dependencies
    print("\n📚 Dependency Check:")
    missing_deps = check_dependencies()
    
    # Check system requirements
    if not check_system_requirements():
        print("\n❌ System requirements not met. Please install required system packages.")
        sys.exit(1)
    
    for path in (REQUIREMENTS, GUI_REQUIREMENTS):
        if not path.is_file():
            print(f"\n❌ {path.name} is missing from {PROJECT_DIR}. Download the project again.")
            return 1

    if missing_deps:
        if ask("\nInstall missing dependencies? (y/n): ") not in ("y", "yes"):
            print("❌ Cannot proceed without required dependencies")
            return 1

    # Smart PyTorch + models installation with hardware detection
    print("\n🧪 Hardware Detection & Acceleration Options")
    has_nvidia = detect_nvidia_gpu()
    has_apple_silicon = detect_apple_silicon()
    
    print(f"Detected NVIDIA GPU: {'Yes' if has_nvidia else 'No'}")
    print(f"Detected Apple Silicon: {'Yes' if has_apple_silicon else 'No'}")
    
    # Provide detailed hardware-specific guidance
    if has_apple_silicon:
        print("\n🍎 Apple Silicon Detected:")
        print("  • Metal acceleration available (~15x faster than CPU)")
        print("  • MPS (Metal Performance Shaders) acceleration also available")
    
    if has_nvidia:
        print("\n🚀 NVIDIA GPU Detected:")
        print("  • CUDA acceleration available (significantly faster than CPU)")
        print("  • Recommended for best performance on NVIDIA hardware")
    
    # Choose default based on hardware
    if has_nvidia:
        default_choice = 'cuda'
        print("\nRecommended: CUDA build for NVIDIA GPU acceleration")
    elif has_apple_silicon:
        default_choice = 'metal'
        print("\nRecommended: Metal acceleration for Apple Silicon")
    else:
        default_choice = 'cpu'
        print("\nRecommended: CPU-only build (no hardware acceleration detected)")
    
    # Present options based on hardware
    available_options = ['cpu']
    option_descriptions = ['CPU-only (universal compatibility)']
    
    if has_nvidia:
        available_options.append('cuda')
        option_descriptions.append('CUDA (NVIDIA GPU acceleration)')
    
    if has_apple_silicon:
        available_options.append('metal')
        option_descriptions.append('Metal (Apple Silicon acceleration)')
    
    # Display available options with descriptions
    print("\nAvailable acceleration options:")
    for i, (option, desc) in enumerate(zip(available_options, option_descriptions)):
        marker = " (recommended)" if option == default_choice else ""
        print(f"  {i+1}. {option} - {desc}{marker}")
    
    options_str = '/'.join(available_options)
    
    choice = ask(f"\nChoose acceleration [{options_str}] (default: {default_choice}): ")

    if choice not in available_options and choice != "":
        print(f"Invalid choice '{choice}', using default: {default_choice}")
        choice = default_choice
    elif choice == "":
        choice = default_choice
    
    failures = install_packages(choice)
    if failures:
        print("\n" + "=" * 50)
        print("❌ Installation did not finish. These steps failed:")
        for step in failures:
            print(f"  • {step}")
        print("=" * 50)
        print("See the messages above, fix the cause and run python install_gui.py again.")
        return 1

    # Create desktop shortcut
    if sys.platform in ['linux', 'darwin']:
        try:
            shortcut_choice = ask("\nCreate desktop shortcut? (y/n): ")
        except KeyboardInterrupt:
            # Everything is installed by now, so only the shortcut is cancelled.
            shortcut_choice = 'n'
            print("\nSkipping desktop shortcut creation.")
        if shortcut_choice in ('y', 'yes'):
            create_desktop_shortcut()
    
    # Final setup and guidance
    print("\n" + "=" * 50)
    print("🎉 Installation completed successfully!")
    print("=" * 50)
    
    print("\n🚀 How to run Stream Whisperer:")
    print("  python start_gui.py")
    print("\n💡 Launcher Information:")
    print("  • start_gui.py: Smart launcher with dependency checks (recommended)")
    print("  • gui_translator.py: Direct entry point (advanced users)")
    
    # Add acceleration-specific guidance based on what was actually installed
    print("\n🎯 Acceleration Configuration:")
    if choice == 'metal':
        print("\n🚀 Metal Acceleration Ready!")
        print("  ✅ pywhispercpp installed successfully")
        print("  🎯 In the GUI, select: 'small (Whisper.cpp - METAL ACCELERATION)'")
        print("  ⚡ Expected performance: ~15x faster than CPU")
        print("  🔄 Fallback options: MPS acceleration or CPU if needed")
    elif choice == 'cuda':
        print("\n⚡ CUDA Acceleration Ready!")
        print("  ✅ CUDA PyTorch and faster-whisper installed")
        print("  🎯 In the GUI, select a CUDA device for GPU acceleration")
        print("  ⚡ Expected performance: Much faster than CPU")
    else:
        print("\n🖥️  CPU Mode Configured")
        print("  ✅ Standard PyTorch and model packages installed")
        if has_apple_silicon:
            print("  🔄 MPS acceleration available as upgrade option")
            print("  💡 Consider re-running with 'metal' option for best performance")
        elif has_nvidia:
            print("  🔄 CUDA acceleration available as upgrade option")
            print("  💡 Consider re-running with 'cuda' option for best performance")
        else:
            print("  ℹ️  CPU processing is your best option on this hardware")
    
    if not venv_ok:
        print("\n⚠️  Virtual Environment Reminder:")
        print("  Remember to activate your virtual environment before running:")
        print("  source .venv/bin/activate")
    
    print("\n" + "=" * 50)
    print("Ready to transcribe and translate streams! 🎤✨")
    print("=" * 50)
    return 0

def main() -> int:
    try:
        return install()
    except KeyboardInterrupt:
        print("\n\n❌ Installation cancelled. Run python install_gui.py again to finish it.")
        return 130


if __name__ == '__main__':
    sys.exit(main())
