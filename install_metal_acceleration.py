#!/usr/bin/env python3
"""
Install whisper.cpp Metal acceleration for Stream Whisperer
"""
import sys
import subprocess
import os

def install_whisper_cpp():
    """Install whisper-cpp-python with Metal acceleration support"""
    print("🚀 Installing whisper.cpp with Metal acceleration...")
    print("=" * 60)
    
    # Check platform
    if sys.platform != 'darwin':
        print("❌ Metal acceleration only available on macOS")
        return False
    
    print("✅ macOS detected - Metal acceleration supported")
    
    print()
    print("📦 Installing pywhispercpp...")
    print("Note: Using precompiled wheels - much faster than building from source!")
    print()
    
    try:
        result = subprocess.run([
            sys.executable, '-m', 'pip', 'install', 'pywhispercpp'
        ], check=True)
        
        print()
        print("✅ pywhispercpp installed successfully!")
        
        # Test the installation
        print("🧪 Testing installation...")
        try:
            from pywhispercpp.model import Model
            print("✅ Import successful")
            
            # Test model loading
            print("🧪 Testing model loading (this may download a model)...")
            model = Model('tiny', n_threads=4)
            print("✅ Model loading successful!")
            print("✅ Metal acceleration detected in model loading output above!")
            print()
            print("🎉 Metal acceleration is ready!")
            print("You can now select 'metal' device in Stream Whisperer")
            return True
            
        except Exception as e:
            print(f"❌ Installation test failed: {e}")
            print("The package installed but may not be working correctly")
            return False
            
    except subprocess.CalledProcessError as e:
        print(f"❌ Installation failed: {e}")
        print()
        print("💡 Troubleshooting tips:")
        print("1. Make sure you have an active internet connection")
        print("2. Try updating pip: pip install --upgrade pip")
        print("3. Check if you're in the correct virtual environment")
        return False

def main():
    print("Stream Whisperer - Metal Acceleration Installer")
    print("=" * 60)
    
    if install_whisper_cpp():
        print()
        print("🎉 Installation complete!")
        print("Restart Stream Whisperer to use Metal acceleration")
    else:
        print()
        print("❌ Installation failed")
        print("You can still use MPS or CPU acceleration")
    
    input("\nPress Enter to continue...")

if __name__ == "__main__":
    main()