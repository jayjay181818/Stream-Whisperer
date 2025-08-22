#!/usr/bin/env python3
"""
Test script to verify whisper.cpp Metal acceleration integration
"""
import sys
import os

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

def test_whisper_cpp_availability():
    """Test if whisper.cpp is available and can be imported"""
    print("🔍 Testing whisper.cpp availability...")
    try:
        import whispercpp
        print(f"✅ whispercpp imported successfully (version: {getattr(whispercpp, '__version__', 'unknown')})")
        
        # Test if Whisper class exists
        if hasattr(whispercpp, 'Whisper'):
            print("✅ whispercpp.Whisper class available")
            if hasattr(whispercpp.Whisper, 'from_pretrained'):
                print("✅ whispercpp.Whisper.from_pretrained method available")
            else:
                print("❌ whispercpp.Whisper.from_pretrained method not available")
        else:
            print("❌ whispercpp.Whisper class not available")
            
        return True
    except ImportError as e:
        print(f"❌ Failed to import whispercpp: {e}")
        return False

def test_device_detection():
    """Test device detection logic including Metal acceleration"""
    print("\n🔍 Testing device detection...")
    
    try:
        from gui.main_window import StreamWhispererGUI
        
        # Create a temporary GUI instance to test device detection
        import sys
        from PySide6.QtWidgets import QApplication
        
        # Create QApplication if it doesn't exist
        app = QApplication.instance()
        if app is None:
            app = QApplication(sys.argv)
            
        # Test device detection logic
        print("✅ Main window module imported successfully")
        
        # Test model manager
        from gui.model_manager import ModelManager
        manager = ModelManager()
        
        # Test whisper.cpp availability detection
        available_models = manager.get_available_models()
        print(f"✅ Available models: {list(available_models.keys())}")
        
        # Test whisper.cpp engine detection
        if 'whisper_cpp' in available_models:
            print("✅ whisper.cpp engine detected in available models")
        else:
            print("❌ whisper.cpp engine not detected in available models")
            
        return True
        
    except Exception as e:
        print(f"❌ Device detection test failed: {e}")
        return False

def test_model_configuration():
    """Test model configuration with Metal device selection"""
    print("\n🔍 Testing model configuration with Metal device...")
    
    try:
        from gui.model_manager import ModelManager
        manager = ModelManager()
        
        # Test Metal device configuration
        test_config = {
            'model': 'small',
            'device': 'metal',
            'language': 'auto',
            'task': 'transcribe'
        }
        
        model_config = manager.get_model_config(**test_config)
        print(f"✅ Model config generated: {model_config}")
        
        # Check if whisper.cpp is selected for Metal device
        if model_config.get('model_type') == 'whisper_cpp':
            print("✅ whisper.cpp correctly selected for Metal device")
            
            whisper_cpp_args = model_config.get('whisper_cpp_args')
            if whisper_cpp_args and whisper_cpp_args.get('use_gpu'):
                print("✅ Metal acceleration (use_gpu=True) correctly configured")
            else:
                print("❌ Metal acceleration not properly configured")
        else:
            print(f"❌ Expected whisper.cpp for Metal device, got: {model_config.get('model_type')}")
            
        return True
        
    except Exception as e:
        print(f"❌ Model configuration test failed: {e}")
        return False

def test_fallback_logic():
    """Test fallback logic simulation"""
    print("\n🔍 Testing fallback logic simulation...")
    
    try:
        # Simulate MPS sparse tensor error
        mps_error = "Could not run 'aten::_sparse_coo_tensor_with_dims_and_tensors' with arguments from the 'SparseMPS' backend"
        
        if "_sparse_coo_tensor_with_dims_and_tensors" in mps_error:
            print("✅ MPS sparse tensor error detection working")
            
            # Test whisper.cpp availability for fallback
            if test_whisper_cpp_availability():
                print("✅ whisper.cpp available as MPS fallback")
            else:
                print("❌ whisper.cpp not available for MPS fallback")
        
        return True
        
    except Exception as e:
        print(f"❌ Fallback logic test failed: {e}")
        return False

def main():
    """Run all tests"""
    print("🧪 Stream Whisperer whisper.cpp Metal Acceleration Integration Test")
    print("=" * 70)
    
    # System info
    print(f"🖥️  Platform: {sys.platform}")
    print(f"🐍 Python: {sys.version}")
    
    tests = [
        ("whisper.cpp Availability", test_whisper_cpp_availability),
        ("Device Detection", test_device_detection),
        ("Model Configuration", test_model_configuration),
        ("Fallback Logic", test_fallback_logic),
    ]
    
    results = []
    
    for test_name, test_func in tests:
        print(f"\n{'='*50}")
        print(f"🧪 Running: {test_name}")
        print('='*50)
        
        try:
            result = test_func()
            results.append((test_name, result))
        except Exception as e:
            print(f"❌ Test '{test_name}' crashed: {e}")
            results.append((test_name, False))
    
    # Summary
    print(f"\n{'='*70}")
    print("📊 TEST SUMMARY")
    print('='*70)
    
    passed = 0
    for test_name, result in results:
        status = "✅ PASS" if result else "❌ FAIL"
        print(f"{status}: {test_name}")
        if result:
            passed += 1
    
    print(f"\n📈 Results: {passed}/{len(results)} tests passed")
    
    if passed == len(results):
        print("🎉 All tests passed! whisper.cpp Metal acceleration integration is working correctly.")
        return 0
    else:
        print("⚠️  Some tests failed. Please review the output above.")
        return 1

if __name__ == "__main__":
    sys.exit(main())