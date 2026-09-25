#!/usr/bin/env python3
"""
GUI Stream Whisperer - Modern interface for real-time transcription/translation.
Entry point for the PySide6-based GUI application.
"""

import sys
import os
import platform
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QDir
from PySide6.QtGui import QIcon

# Add current directory to path for imports
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Enable PyTorch MPS CPU fallback automatically on macOS to avoid unsupported op crashes
if sys.platform == 'darwin':
    os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")

from core.utils import add_torch_lib_to_dll_search_path
from gui.main_window import MainWindow
from gui.style import build_stylesheet


APP_USER_MODEL_ID = "StreamWhisperer.StreamWhisperer"


def resource_path(*parts):
    """Resolve bundled or source-tree resource paths."""
    base_dir = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base_dir, *parts)


def configure_windows_app_identity():
    """Help Windows associate the Python-hosted GUI with the app icon/taskbar group."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except Exception:
        pass


def load_app_icon():
    """Load the app icon from the assets folder when available."""
    for icon_name in ("app_icon.ico", "app_icon.png"):
        icon_path = resource_path("assets", icon_name)
        if os.path.exists(icon_path):
            icon = QIcon(icon_path)
            if not icon.isNull():
                return icon
    return QIcon()


def main():
    """Main entry point for GUI application"""
    configure_windows_app_identity()

    # Create application
    app = QApplication(sys.argv)
    
    # Set application properties
    app.setApplicationName("Stream Whisperer")
    app.setApplicationVersion("1.0.9")
    app.setOrganizationName("StreamWhisperer")
    
    # Set application icon when available.
    app_icon = load_app_icon()
    if not app_icon.isNull():
        app.setWindowIcon(app_icon)
    
    # Ensure Windows can resolve Torch-shipped CUDA/cuDNN DLLs when present
    try:
        add_torch_lib_to_dll_search_path()
    except Exception:
        pass

    # Apply the application-wide dark stylesheet before constructing windows
    app.setStyleSheet(build_stylesheet())

    # Create and show main window
    window = MainWindow()
    if not app_icon.isNull():
        window.setWindowIcon(app_icon)

    window.show()
    
    # Start event loop
    return app.exec()


if __name__ == '__main__':
    sys.exit(main())
