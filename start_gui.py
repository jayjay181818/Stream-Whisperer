#!/usr/bin/env python3
"""
Stream Whisperer GUI - Cross-Platform Startup Script
This script handles virtual environment activation and launches the GUI application
Works on Windows, macOS, and Linux
"""

import os
import sys
import subprocess
import platform
from pathlib import Path

def print_header():
    """Print startup header"""
    print("🚀 Starting Stream Whisperer GUI...")
    print("=" * 50)

def print_footer():
    """Print session end footer"""
    print("=" * 50)
    print("🏁 Stream Whisperer GUI session ended")

def get_script_directory():
    """Get the directory where this script is located"""
    return Path(__file__).parent.absolute()

def get_venv_path():
    """Get virtual environment path based on OS"""
    script_dir = get_script_directory()
    venv_dir = script_dir / ".venv"
    
    if platform.system() == "Windows":
        return venv_dir / "Scripts"
    else:
        return venv_dir / "bin"

def get_python_executable():
    """Get Python executable path in virtual environment"""
    venv_path = get_venv_path()
    
    if platform.system() == "Windows":
        return venv_path / "python.exe"
    else:
        return venv_path / "python"

def check_venv_exists():
    """Check if virtual environment exists"""
    venv_path = get_venv_path()
    python_exe = get_python_executable()
    
    if not venv_path.exists() or not python_exe.exists():
        print("❌ Virtual environment not found")
        print("\nPlease run the setup first:")
        print("  python -m venv .venv")
        if platform.system() == "Windows":
            print("  .venv\\Scripts\\activate")
        else:
            print("  source .venv/bin/activate")
        print("  pip install -r requirements-gui.txt")
        return False
    
    return True

def check_dependencies(python_exe):
    """Check if required dependencies are installed"""
    print("🔍 Checking dependencies...")
    
    try:
        result = subprocess.run([str(python_exe), "-c", "import PySide6"],
                                capture_output=True, text=True)
        if result.returncode != 0:
            print("❌ PySide6 not found. Installing dependencies...")
            
            # Install dependencies
            install_result = subprocess.run([str(python_exe), "-m", "pip", "install", "-r", "requirements-gui.txt"],
                                            capture_output=True, text=True)
            
            if install_result.returncode != 0:
                print("❌ Failed to install dependencies")
                print("Error:", install_result.stderr)
                return False
                
            print("✅ Dependencies installed successfully")
        else:
            print("✅ PySide6 found")
        
        # Quick PyTorch check
        torch_check = subprocess.run([str(python_exe), "-c", "import torch"],
                                     capture_output=True, text=True)
        if torch_check.returncode != 0:
            print("❌ PyTorch not found in this environment.")
            print("   Run: python install_gui.py")
            print("   Then re-run this launcher.")
            return False
        else:
            torch_info = subprocess.run(
                [str(python_exe), "-c",
                 "import torch; print(f'✅ PyTorch {torch.__version__} | CUDA available: {torch.cuda.is_available()}')"],
                capture_output=True, text=True)
            print(torch_info.stdout.strip())
        
        return True
        
    except Exception as e:
        print(f"❌ Error checking dependencies: {e}")
        return False

def show_usage_tips():
    """Show usage tips to the user"""
    print("\n💡 Usage Tips:")
    print("   • Enter stream URLs like: https://twitch.tv/channel")
    print("   • Select model size (small recommended for real-time)")
    print("   • Choose language or leave as 'auto'")
    print("   • Click Connect to start transcription")
    print("   • Use Export to save transcripts in various formats")

def show_system_info(python_exe):
    """Show system information"""
    print("\n🔧 System Check:")
    try:
        version_result = subprocess.run([str(python_exe), "--version"], 
                                      capture_output=True, text=True)
        print(f"   • Python: {version_result.stdout.strip()}")
    except:
        print("   • Python: Version check failed")
    
    print(f"   • Platform: {platform.system()} {platform.release()}")
    print(f"   • Working Dir: {get_script_directory()}")

def launch_gui(python_exe):
    """Launch the GUI application"""
    gui_script = get_script_directory() / "gui_translator.py"
    
    if not gui_script.exists():
        print("❌ GUI application not found: gui_translator.py")
        return False
    
    print("🖥️  Launching Stream Whisperer GUI...")
    show_usage_tips()
    
    try:
        show_system_info(python_exe)
        print("\n" + "=" * 50)
        print("Starting application...")
        
        # Launch the GUI application with MPS fallback on macOS (avoid unsupported op crashes)
        env = os.environ.copy()
        env["PATH"] = str(get_venv_path()) + os.pathsep + env.get("PATH", "")
        if platform.system() == "Darwin":
            env.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")

        result = subprocess.run([str(python_exe), str(gui_script)], env=env)
        
        if result.returncode != 0:
            print(f"\n❌ Application exited with error code: {result.returncode}")
            print("\n🔧 Troubleshooting:")
            print("   1. Check if all dependencies are installed:")
            print("      python install_gui.py")
            print("\n   2. Test components individually:")
            print("      python test_minimal_gui.py")
            print("\n   3. Re-run the installer:")
            print("      python install_gui.py")
            return False
        else:
            print("\n✅ Application closed successfully")
            return True
            
    except KeyboardInterrupt:
        print("\n\n⚠️  Application interrupted by user")
        return True
    except Exception as e:
        print(f"\n❌ Error launching application: {e}")
        return False

def main():
    """Main entry point"""
    print_header()
    
    try:
        # Change to script directory
        script_dir = get_script_directory()
        os.chdir(script_dir)
        print(f"📁 Working directory: {script_dir}")
        
        # Check virtual environment
        if not check_venv_exists():
            return 1
        
        python_exe = get_python_executable()
        print(f"🐍 Using Python: {python_exe}")
        
        # Check dependencies
        if not check_dependencies(python_exe):
            return 1
        
        # Launch GUI
        success = launch_gui(python_exe)
        return 0 if success else 1
        
    except Exception as e:
        print(f"❌ Fatal error: {e}")
        return 1
    
    finally:
        print_footer()

if __name__ == "__main__":
    sys.exit(main())
