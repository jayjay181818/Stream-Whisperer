"""Isolate standalone GUI checks from the desktop and the user's native settings and credentials."""

import os
import tempfile
from pathlib import Path
from uuid import uuid4

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings

from core import secret_store


class MemoryCredentials:
    """Stands in for the system credential store, with the same methods as a keyring backend."""

    def __init__(self):
        self.entries = {}
        self.calls = []

    def get_password(self, service, username):
        self.calls.append(("get", username))
        return self.entries.get((service, username))

    def set_password(self, service, username, password):
        self.calls.append(("set", username))
        self.entries[service, username] = password

    def delete_password(self, service, username):
        self.calls.append(("delete", username))
        del self.entries[service, username]


# Importing this module is enough to keep a test away from the user's real credentials.
secret_store.use_test_backend(MemoryCredentials())

_directory = tempfile.TemporaryDirectory(prefix="stream-whisperer-test-")


def temporary_settings():
    """Give each test its own INI file (no registry access) and an empty credential store."""
    secret_store.use_test_backend(MemoryCredentials())
    path = Path(_directory.name) / f"{uuid4().hex}.ini"
    settings = QSettings(str(path), QSettings.Format.IniFormat)
    settings.setFallbacksEnabled(False)
    return settings
