#!/usr/bin/env python3
"""
Minimal GUI test to isolate crash cause
"""

import os
import sys

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtWidgets import QApplication, QMainWindow, QWidget, QVBoxLayout

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

def test_basic(app):
    """Test basic window"""
    print("Test 1: Basic QMainWindow...")
    window = QMainWindow()
    window.setWindowTitle("Test Window")
    window.show()
    window.close()
    print("✅ Basic window created")
    return 0

def test_with_theme(app):
    """Test with application stylesheet"""
    print("Test 2: Window with stylesheet...")
    from gui.style import build_stylesheet

    window = QMainWindow()
    window.setWindowTitle("Test Window with Stylesheet")

    app.setStyleSheet(build_stylesheet())

    window.show()
    window.close()
    print("✅ Stylesheet applied")
    return 0

def test_with_detachable(app):
    """Test with DetachableTranscriptWindow"""
    print("Test 3: Window with detachable...")
    from gui.main_window import DetachableTranscriptWindow
    
    window = QMainWindow()
    window.setWindowTitle("Test Window")
    
    # Create detachable window (but don't show it)
    detached = DetachableTranscriptWindow()
    
    window.show()
    detached.close()
    window.close()
    print("✅ Detachable window created")
    return 0

def test_panels(app):
    """Test layout panel widgets"""
    print("Test 4: Layout panels...")
    from gui.panels import ConnectionBar, TranscriptPanel, SettingsPanel, CollapsibleSection

    window = QMainWindow()
    window.setWindowTitle("Test Layout Panels")

    central = QWidget()
    window.setCentralWidget(central)
    layout = QVBoxLayout(central)

    layout.addWidget(ConnectionBar())
    layout.addWidget(TranscriptPanel())
    layout.addWidget(SettingsPanel())
    layout.addWidget(CollapsibleSection("Section", expanded=True))

    window.show()
    window.close()
    print("✅ Layout panels created")
    return 0

if __name__ == '__main__':
    tests = [
        ("Basic Window", test_basic),
        ("With Stylesheet", test_with_theme),
        ("With Detachable", test_with_detachable),
        ("Layout Panels", test_panels),
    ]
    
    print("="*50)
    print("Minimal GUI Tests")
    print("="*50)
    
    app = QApplication.instance() or QApplication(sys.argv)
    failures = 0
    for name, test_func in tests:
        print(f"\n{name}:")
        try:
            test_func(app)
            print(f"✅ {name} PASSED")
        except Exception as e:
            failures += 1
            print(f"❌ {name} FAILED: {e}")
            import traceback
            traceback.print_exc()
    
    print("\n" + "="*50)
    if failures:
        print(f"{failures} test(s) failed")
        sys.exit(1)
    print("All tests passed")
    print("="*50)

