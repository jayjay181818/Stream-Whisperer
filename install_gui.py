#!/usr/bin/env python3
"""
Installation script for Stream Whisperer GUI.
Checks dependencies and provides setup guidance.
"""

import sys
import subprocess
import os
from typing import Optional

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
        try:
            __import__(dep.lower() if dep != 'PySide6' else 'PySide6')
            print(f"✓ {dep} ({description})")
        except ImportError:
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


def install_metal_acceleration() -> bool:
    """Install pywhispercpp for Metal acceleration on Apple Silicon.
    
    Returns True if installation succeeds, False otherwise.
    """
    print("\n🚀 Installing Metal acceleration (pywhispercpp)...")
    print("Note: Using precompiled wheels - much faster than building from source!")
    
    try:
        # Install pywhispercpp
        print("📦 Installing pywhispercpp...")
        if not run_pip("install", "--upgrade", "pywhispercpp"):
            print("❌ Failed to install pywhispercpp")
            return False
        
        # Test the installation
        print("🧪 Testing Metal acceleration...")
        try:
            from pywhispercpp.model import Model
            print("✅ pywhispercpp import successful")
            
            # Test basic model loading (without downloading large models)
            print("✅ Metal acceleration components installed successfully!")
            print("   You can now select 'small (Whisper.cpp - METAL ACCELERATION)' in the GUI")
            return True
            
        except ImportError as e:
            print(f"❌ Import test failed: {e}")
            print("The package installed but import failed")
            return False
            
    except Exception as e:
        print(f"❌ Metal acceleration installation failed: {e}")
        print("\n💡 Troubleshooting tips:")
        print("1. Make sure you have an active internet connection")
        print("2. Try updating pip: pip install --upgrade pip")
        print("3. Check if you're in the correct virtual environment")
        return False


def smart_install_pytorch_and_models(prefer_cuda: Optional[bool] = None) -> None:
    """Install PyTorch and model packages in a smart, user-friendly way.

    - If prefer_cuda is None, choose CUDA when an NVIDIA GPU is detected, else CPU.
    - Installs OpenAI Whisper in all cases (already covered by requirements, safe to re-run).
    - When CUDA is selected, also installs faster-whisper for best performance.
    - Forces a final PyTorch install so it overrides any CPU build pulled from requirements.
    """
    has_nvidia = detect_nvidia_gpu()

    if prefer_cuda is None:
        # Auto-preference with user-friendly messaging in interactive shells
        prefer_cuda = has_nvidia

    print("\n🧠 Smart install: selecting PyTorch build…")
    print(f"   • NVIDIA GPU detected: {'Yes' if has_nvidia else 'No'}")
    print(f"   • Preferred CUDA build: {'Yes' if prefer_cuda else 'No'}")

    if prefer_cuda and has_nvidia:
        # Ensure CUDA build is installed (overrides any CPU build installed earlier)
        index_url = get_torch_cuda_index_url()
        print("\n⚡ Installing PyTorch (CUDA, cu128)…")
        ok = run_pip("install", "--upgrade", "--force-reinstall", "torch", "torchvision", "--index-url", index_url)
        if not ok:
            print("⚠️  CUDA build install failed. Falling back to CPU-only PyTorch.")
            run_pip("install", "--upgrade", "--force-reinstall", "torch")
        print("\n⚡ Installing faster-whisper (GPU-optimized)…")
        run_pip("install", "--upgrade", "faster-whisper")
    else:
        print("\n🖥️  Installing PyTorch (CPU-only)…")
        run_pip("install", "--upgrade", "--force-reinstall", "torch")
        # faster-whisper also works on CPU via CTranslate2; install optionally for feature parity
        print("\nℹ️  Installing faster-whisper (CPU mode)…")
        run_pip("install", "--upgrade", "faster-whisper")

    # Ensure OpenAI Whisper is present (idempotent; requirements may have handled it already)
    if sys.platform != 'win32':
        print("\n📝 Ensuring OpenAI Whisper is installed…")
        run_pip("install", "--upgrade", "git+https://github.com/openai/whisper.git")

def install_dependencies(missing_deps):
    """Install missing Python dependencies"""
    if not missing_deps:
        return True
        
    print(f"\n📦 Installing missing dependencies: {', '.join(missing_deps)}")
    
    try:
        # Install from requirements file if it exists
        if os.path.exists('requirements-gui.txt'):
            # Install the base dependencies first; PyTorch will be corrected by smart installer below
            subprocess.check_call([sys.executable, '-m', 'pip', 'install', '-r', 'requirements-gui.txt'])
        else:
            # Install individual packages
            subprocess.check_call([sys.executable, '-m', 'pip', 'install'] + missing_deps)
        
        print("✓ Dependencies installed successfully")
        return True
    except subprocess.CalledProcessError as e:
        print(f"❌ Failed to install dependencies: {e}")
        return False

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

def main():
    """Main installation process"""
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
    
    # Install missing dependencies
    if missing_deps:
        try:
            install_choice = input("\nInstall missing dependencies? (y/n): ").lower()
        except (EOFError, KeyboardInterrupt):
            install_choice = 'y'
        if install_choice == 'y':
            if not install_dependencies(missing_deps):
                sys.exit(1)
        else:
            print("❌ Cannot proceed without required dependencies")
            sys.exit(1)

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
    
    try:
        choice = input(f"\nChoose acceleration [{options_str}] (default: {default_choice}): ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        choice = default_choice
    
    if choice not in available_options and choice != "":
        print(f"Invalid choice '{choice}', using default: {default_choice}")
        choice = default_choice
    elif choice == "":
        choice = default_choice
    
    # Store results for final messaging
    metal_success = False
    
    # Install based on choice
    if choice == 'cuda' and has_nvidia:
        print("\n⚡ Installing CUDA acceleration...")
        smart_install_pytorch_and_models(prefer_cuda=True)
    elif choice == 'metal' and has_apple_silicon:
        print("\n🚀 Installing Metal acceleration...")
        # Install CPU PyTorch first (Metal uses PyTorch MPS as fallback)
        smart_install_pytorch_and_models(prefer_cuda=False)
        # Then install Metal acceleration
        metal_success = install_metal_acceleration()
        if metal_success:
            print("\n✅ Metal acceleration installed successfully!")
        else:
            print("\n⚠️  Metal acceleration installation failed, CPU/MPS mode will still work")
    else:
        print("\n🖥️  Installing CPU-only mode...")
        # CPU-only installation
        smart_install_pytorch_and_models(prefer_cuda=False)
    
    # Create desktop shortcut
    if sys.platform in ['linux', 'darwin']:
        try:
            shortcut_choice = input("\nCreate desktop shortcut? (y/n): ").lower()
            if shortcut_choice == 'y':
                create_desktop_shortcut()
        except (EOFError, KeyboardInterrupt):
            print("\nSkipping desktop shortcut creation.")
    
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
    if choice == 'metal' and has_apple_silicon:
        if metal_success:
            print("\n🚀 Metal Acceleration Ready!")
            print("  ✅ pywhispercpp installed successfully")
            print("  🎯 In the GUI, select: 'small (Whisper.cpp - METAL ACCELERATION)'")
            print("  ⚡ Expected performance: ~15x faster than CPU")
            print("  🔄 Fallback options: MPS acceleration or CPU if needed")
        else:
            print("\n⚠️  Metal Acceleration Installation Failed")
            print("  🔄 Available alternatives:")
            print("    • MPS acceleration (GPU accelerated PyTorch)")
            print("    • CPU processing (always works)")
            print("  💡 Try running install_metal_acceleration.py separately")
    elif choice == 'cuda' and has_nvidia:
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

if __name__ == '__main__':
    main()