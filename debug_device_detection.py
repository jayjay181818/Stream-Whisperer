#!/usr/bin/env python3
"""
Debug script to check device detection in GUI context
"""

import sys
import os

def check_cuda_in_gui_context():
    """Check CUDA availability in the same context as the GUI"""
    print("🔍 Debugging Device Detection in GUI Context")
    print("=" * 50)
    
    print(f"Python executable: {sys.executable}")
    print(f"Python version: {sys.version}")
    print(f"Working directory: {os.getcwd()}")
    print(f"Python path: {sys.path[:3]}...")  # First 3 entries
    
    print("\n📦 Import Testing:")
    
    # Test PyTorch import
    try:
        import torch
        print("✅ PyTorch import: SUCCESS")
        print(f"   Version: {torch.__version__}")
        print(f"   Location: {torch.__file__}")
        
        # Test CUDA
        print(f"\n🔥 CUDA Testing:")
        print(f"   CUDA available: {torch.cuda.is_available()}")
        
        if torch.cuda.is_available():
            print(f"   CUDA version: {torch.version.cuda}")
            print(f"   Device count: {torch.cuda.device_count()}")
            print(f"   Device name: {torch.cuda.get_device_name(0)}")
            print(f"   Current device: {torch.cuda.current_device()}")
            
            # Test device creation
            try:
                test_tensor = torch.tensor([1.0]).cuda()
                print("✅ CUDA tensor creation: SUCCESS")
            except Exception as e:
                print(f"❌ CUDA tensor creation failed: {e}")
        else:
            print("❌ CUDA not available")
            
        # Test MPS on macOS
        if hasattr(torch.backends, 'mps') and torch.backends.mps.is_available():
            print(f"\n🔥 MPS Testing:")
            print(f"   MPS available: True")
            print(f"   MPS built: {torch.backends.mps.is_built()}")
            
            try:
                test_tensor = torch.tensor([1.0]).to('mps')
                print("✅ MPS tensor creation: SUCCESS")
            except Exception as e:
                print(f"❌ MPS tensor creation failed: {e}")
        else:
            print(f"\n🔥 MPS Testing:")
            print(f"   MPS available: False")
            
    except ImportError as e:
        print(f"❌ PyTorch import failed: {e}")
        return False
    except Exception as e:
        print(f"❌ PyTorch error: {e}")
        return False
    
    # Test PySide6 import
    print(f"\n🖥️ GUI Framework Testing:")
    try:
        from PySide6.QtWidgets import QApplication
        print("✅ PySide6 import: SUCCESS")
    except ImportError as e:
        print(f"❌ PySide6 import failed: {e}")
    
    return True

def simulate_gui_device_detection():
    """Simulate the exact device detection logic from main_window.py"""
    print("\n🎯 Simulating GUI Device Detection Logic:")
    print("=" * 50)
    
    # This is the exact code from main_window.py lines 537-550
    device_options = []
    tooltip_message = ""
    
    try:
        import torch
        print(f"✅ Torch import successful in simulation")
        
        if torch.cuda.is_available():
            device_options = ["auto", "cuda", "cpu"]
            default_device = "auto"
            tooltip_message = "CUDA GPU detected - 'auto' will use GPU when available"
            print(f"✅ CUDA detected - options: {device_options}")
            print(f"   Default: {default_device}")
            print(f"   Tooltip: {tooltip_message}")
        elif hasattr(torch.backends, 'mps') and torch.backends.mps.is_available():
            device_options = ["auto", "mps", "cpu"]
            default_device = "auto"
            tooltip_message = "Apple Metal Performance Shaders (MPS) detected - 'auto' will use MPS when available"
            print(f"✅ MPS detected - options: {device_options}")
            print(f"   Default: {default_device}")
            print(f"   Tooltip: {tooltip_message}")
        else:
            device_options = ["cpu"]
            default_device = "cpu"
            tooltip_message = "No GPU acceleration detected - using CPU only"
            print(f"❌ No GPU detected - options: {device_options}")
            print(f"   Default: {default_device}")
            print(f"   Tooltip: {tooltip_message}")
            
    except ImportError:
        device_options = ["cpu"]
        default_device = "cpu"
        tooltip_message = "PyTorch not detected - using CPU only"
        print(f"❌ PyTorch import failed - options: {device_options}")
        print(f"   Default: {default_device}")
        print(f"   Tooltip: {tooltip_message}")
    
    return device_options, default_device, tooltip_message

def test_gui_initialization():
    """Test actual GUI initialization with device detection"""
    print("\n🖥️ Testing GUI Initialization:")
    print("=" * 50)
    
    try:
        # Minimal GUI test without full window
        from PySide6.QtWidgets import QApplication, QComboBox
        from PySide6.QtCore import Qt
        
        # Create minimal app (don't show window)
        app = QApplication.instance()
        if app is None:
            app = QApplication([])
        
        # Test device combo creation
        device_combo = QComboBox()
        
        # Apply the same logic as main_window.py
        try:
            import torch
            if torch.cuda.is_available():
                device_combo.addItems(["auto", "cuda", "cpu"])
                device_combo.setCurrentText("auto")
                print("✅ GUI device combo populated with CUDA options")
                print(f"   Items: {[device_combo.itemText(i) for i in range(device_combo.count())]}")
                print(f"   Current: {device_combo.currentText()}")
            else:
                device_combo.addItems(["cpu"])
                device_combo.setCurrentText("cpu")
                print("❌ GUI device combo populated with CPU only")
                print(f"   Items: {[device_combo.itemText(i) for i in range(device_combo.count())]}")
        except ImportError:
            device_combo.addItems(["cpu"])
            device_combo.setCurrentText("cpu")
            print("❌ GUI device combo - PyTorch import failed")
        
        # Don't exec the app, just test creation
        app.quit()
        return True
        
    except Exception as e:
        print(f"❌ GUI test failed: {e}")
        return False

def main():
    """Run all diagnostic tests"""
    print("🚀 Stream Whisperer - Device Detection Debug")
    print("=" * 60)
    
    # Test 1: Basic CUDA detection
    cuda_works = check_cuda_in_gui_context()
    
    # Test 2: Simulate GUI logic
    device_options, default_device, tooltip = simulate_gui_device_detection()
    
    # Test 3: Test actual GUI
    gui_works = test_gui_initialization()
    
    # Summary
    print("\n📋 Debug Summary:")
    print("=" * 50)
    print(f"PyTorch + CUDA working: {'✅' if cuda_works else '❌'}")
    print(f"Expected device options: {device_options}")
    print(f"Expected default: {default_device}")
    print(f"GUI test passed: {'✅' if gui_works else '❌'}")
    
    if cuda_works and device_options == ["cpu"]:
        print("\n🔧 ISSUE IDENTIFIED:")
        print("   PyTorch + CUDA work fine, but GUI logic isn't detecting them properly")
        print("   This suggests an environment or import timing issue in the GUI")
    elif cuda_works and "cuda" in device_options:
        print("\n✅ DETECTION SHOULD WORK:")
        print("   All components are working - the issue may be in GUI state or refresh")
    
    return 0

if __name__ == "__main__":
    sys.exit(main())
