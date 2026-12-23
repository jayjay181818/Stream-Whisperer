#!/usr/bin/env python3
"""
Quick GUI test to see device detection output
"""

import sys
import os

from gui_test_support import temporary_settings

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

def test_device_detection_in_gui():
    """Test the actual device detection in GUI context"""
    print("🔍 Testing Device Detection in GUI")
    
    try:
        # Import GUI components
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from gui.main_window import MainWindow
        from PySide6.QtWidgets import QApplication
        
        # Create minimal app
        app = QApplication.instance()
        if app is None:
            app = QApplication([])
        
        print("Creating MainWindow instance...")
        
        # This should trigger the device detection code with debug output
        window = MainWindow(settings=temporary_settings())
        
        # Check what devices are available in the combo
        if hasattr(window, 'device_combo'):
            items = [window.device_combo.itemText(i) for i in range(window.device_combo.count())]
            current = window.device_combo.currentText()
            tooltip = window.device_combo.toolTip()
            
            print(f"Device combo items: {items}")
            print(f"Current selection: {current}")
            print(f"Tooltip: {tooltip}")
        else:
            print("❌ device_combo not found in window")
        
        app.quit()
        return True
        
    except Exception as e:
        print(f"❌ Error: {e}")
        import traceback
        traceback.print_exc()
        return False

if __name__ == "__main__":
    test_device_detection_in_gui()
