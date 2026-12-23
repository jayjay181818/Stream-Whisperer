"""Isolate standalone GUI checks from the desktop and the user's native settings."""

import os
import tempfile
from pathlib import Path
from uuid import uuid4

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings

_directory = tempfile.TemporaryDirectory(prefix="stream-whisperer-test-")


def temporary_settings():
    """Give each test its own INI file, including on Windows (no registry access)."""
    path = Path(_directory.name) / f"{uuid4().hex}.ini"
    settings = QSettings(str(path), QSettings.Format.IniFormat)
    settings.setFallbacksEnabled(False)
    return settings
