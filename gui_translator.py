#!/usr/bin/env python3
"""
GUI Stream Whisperer - Modern interface for real-time transcription/translation.
Entry point for the PySide6-based GUI application.
"""

import sys
import os
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QDir
from PySide6.QtGui import QIcon

# Add current directory to path for imports
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from gui.main_window import MainWindow


def main():
    """Main entry point for GUI application"""
    # Create application
    app = QApplication(sys.argv)
    
    # Set application properties
    app.setApplicationName("Stream Whisperer")
    app.setApplicationVersion("1.0.0")
    app.setOrganizationName("StreamWhisperer")
    
    # Set application icon (if available)
    # app.setWindowIcon(QIcon("icon.png"))
    
    # Create and show main window
    window = MainWindow()
    window.show()
    
    # Start event loop
    return app.exec()


if __name__ == '__main__':
    sys.exit(main())