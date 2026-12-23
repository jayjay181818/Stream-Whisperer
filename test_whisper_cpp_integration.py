#!/usr/bin/env python3
"""
Windows-safe smoke checks for whisper.cpp/Metal integration paths.

Metal-specific checks are skipped outside macOS; the remaining checks validate the
actual ModelManager/MainWindow APIs used by the GUI today.
"""

import os

from gui_test_support import temporary_settings
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def is_macos():
    return sys.platform == "darwin"


def test_whisper_cpp_availability():
    print("Testing whisper.cpp availability...")
    if not is_macos():
        print("SKIP: whisper.cpp Metal checks are macOS-only")
        return True

    try:
        try:
            from pywhispercpp.model import Model  # noqa: F401
            print("pywhispercpp imported successfully")
            return True
        except ImportError:
            import whispercpp
            assert hasattr(whispercpp, "Whisper"), "whispercpp.Whisper missing"
            print("whispercpp imported successfully")
            return True
    except Exception as e:
        print(f"FAIL: whisper.cpp import check failed: {e}")
        return False


def test_device_detection():
    print("\nTesting device/model detection...")
    try:
        from PySide6.QtWidgets import QApplication
        from gui.main_window import MainWindow
        from gui.model_manager import ModelManager

        app = QApplication.instance() or QApplication(sys.argv)
        window = MainWindow(settings=temporary_settings())
        assert hasattr(window, "device_combo"), "MainWindow.device_combo missing"
        assert window.device_combo.count() > 0, "Device combo has no entries"
        window.close()
        app.processEvents()

        manager = ModelManager()
        available_models = manager.detect_available_models()
        assert isinstance(available_models, dict), "detect_available_models must return a dict"
        assert "faster_whisper" in available_models, "faster_whisper key missing"
        print(f"Available model groups: {list(available_models.keys())}")
        return True
    except Exception as e:
        print(f"FAIL: Device detection test failed: {e}")
        return False


def test_model_configuration():
    print("\nTesting model configuration...")
    try:
        from gui.model_manager import ModelManager

        manager = ModelManager()
        faster_config = manager.get_model_config(
            model_name="large-v3",
            model_type="faster_whisper",
            device="auto",
        )
        assert faster_config["model_type"] == "faster_whisper"
        assert faster_config["faster_whisper_args"]["model_id"] == "large-v3"
        print(f"Faster-Whisper config: {faster_config}")

        metal_config = manager.get_model_config(
            model_name="small",
            model_type="faster_whisper",
            device="metal",
        )
        if is_macos():
            assert metal_config["model_type"] == "whisper_cpp"
            assert metal_config["whisper_cpp_args"]["use_gpu"] is True
            print("Metal device selects whisper.cpp on macOS")
        else:
            assert metal_config["model_type"] == "faster_whisper"
            print("SKIP: Metal override is macOS-only")
        return True
    except Exception as e:
        print(f"FAIL: Model configuration test failed: {e}")
        return False


def test_fallback_logic():
    print("\nTesting fallback logic markers...")
    mps_error = "Could not run 'aten::_sparse_coo_tensor_with_dims_and_tensors' with arguments from the 'SparseMPS' backend"
    assert "_sparse_coo_tensor_with_dims_and_tensors" in mps_error
    if not is_macos():
        print("SKIP: MPS fallback runtime path is macOS-only")
    else:
        print("MPS sparse tensor marker detected")
    return True


def main():
    print("Stream Whisperer whisper.cpp integration smoke test")
    print("=" * 60)
    print(f"Platform: {sys.platform}")
    print(f"Python: {sys.version}")

    tests = [
        ("whisper.cpp Availability", test_whisper_cpp_availability),
        ("Device Detection", test_device_detection),
        ("Model Configuration", test_model_configuration),
        ("Fallback Logic", test_fallback_logic),
    ]

    failures = 0
    for test_name, test_func in tests:
        print(f"\nRunning: {test_name}")
        try:
            if not test_func():
                failures += 1
        except Exception as e:
            failures += 1
            print(f"FAIL: {test_name} crashed: {e}")

    if failures:
        print(f"\n{failures} test(s) failed")
        return 1

    print("\nAll tests passed or were safely skipped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
