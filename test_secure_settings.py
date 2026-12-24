"""Offscreen checks for keeping secrets out of the settings and saving changes promptly."""

import contextlib
import io
import logging
import sys
import time
import traceback
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from gui_test_support import MemoryCredentials, temporary_settings
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from shiboken6 import isValid

from core import secret_store
from core.secret_store import SecretStore, SecretStoreError, SecretStoreUnavailable
from gui.main_window import MainWindow

TOKEN = "token-S3CRET-abc123"
PASSWORD = "pässword-S3CRET;,=%"
FIELDS = {"twitch_auth_token": "twitch_token_input", "proxy_password": "proxy_password_input"}


class BrokenCredentials(MemoryCredentials):
    """Fails like a locked store, with the secret in the backend's own error message."""

    def __init__(self, *broken):
        super().__init__()
        self.broken = set(broken)

    def get_password(self, service, username):
        if "get" in self.broken:
            raise RuntimeError("locked")
        value = super().get_password(service, username)
        return value[:-1] if value and "truncate" in self.broken else value

    def set_password(self, service, username, password):
        if "set" in self.broken:
            raise RuntimeError(f"cannot store {password}")
        super().set_password(service, username, password)

    def delete_password(self, service, username):
        if "delete" in self.broken:
            raise RuntimeError("locked")
        super().delete_password(service, username)


class SecureSettingsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.settings = temporary_settings()
        self.store = self.use(MemoryCredentials())
        warning = patch("gui.main_window.QMessageBox.warning")
        self.warning = warning.start()
        self.addCleanup(warning.stop)

    def use(self, backend):
        self.store = backend
        secret_store.use_test_backend(backend)
        return backend

    def window(self):
        window = MainWindow(settings=self.settings)
        self.addCleanup(lambda: isValid(window) and window.close())
        window.show()
        self.app.processEvents()
        return window

    def stored(self):
        return {username: value for (_, username), value in self.store.entries.items()}

    def file_text(self):
        self.settings.sync()
        path = Path(self.settings.fileName())
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def old_version_settings(self):
        self.settings.setValue("twitch_auth_token", TOKEN)
        self.settings.setValue("proxy_password", PASSWORD)
        self.assertIn("S3CRET", self.file_text())

    def wait_for(self, condition, seconds=5):
        deadline = time.monotonic() + seconds
        while not condition():
            self.assertLess(time.monotonic(), deadline, "timed out")
            QTest.qWait(50)

    def notice(self, window):
        self.assertFalse(window._secret_notice.isHidden())
        self.assertIn("Problem with", window._secret_notice.text())
        self.assertNotIn("S3CRET", window._secret_notice.toolTip() + window._secret_notice.text())
        return window._secret_notice.toolTip()

    def test_plain_text_is_moved_to_the_credential_store(self):
        self.old_version_settings()
        window = self.window()
        self.assertEqual(self.stored(), {"twitch_auth_token": TOKEN, "proxy_password": PASSWORD})
        self.assertNotIn("S3CRET", self.file_text())
        for key, field in FIELDS.items():
            self.assertFalse(self.settings.contains(key), key)
            self.assertEqual(getattr(window, field).text(), self.stored()[key])
        self.assertTrue(window._secret_notice.isHidden())
        window.close()
        restored = self.window()
        self.assertEqual(restored.twitch_token_input.text(), TOKEN)
        self.assertEqual(restored.get_config()["twitch_auth_token"], TOKEN)
        self.assertEqual(restored.proxy_password_input.text(), PASSWORD)

    def test_new_secrets_never_reach_the_settings_file(self):
        window = self.window()
        window.twitch_token_input.setText(TOKEN)
        window.proxy_password_input.setText(PASSWORD)
        window.save_settings()
        self.assertNotIn("S3CRET", self.file_text())
        self.assertEqual(self.stored(), {"twitch_auth_token": TOKEN, "proxy_password": PASSWORD})
        window.close()
        self.assertNotIn("S3CRET", self.file_text())
        self.assertEqual(self.window().twitch_token_input.text(), TOKEN)

    def test_failed_migration_keeps_the_old_value(self):
        for fault in ("set", "get", "truncate"):
            with self.subTest(fault):
                self.settings = temporary_settings()
                self.use(BrokenCredentials(fault))
                self.old_version_settings()
                window = self.window()
                self.assertEqual(window.twitch_token_input.text(), TOKEN)
                self.assertEqual(window.proxy_password_input.text(), PASSWORD)
                self.assertIn("still saved as plain text", self.notice(window))
                self.assertLess(window.minimumSizeHint().width(), window.width())
                window.interval_spin.setValue(9)
                window.close()
                self.assertEqual(self.settings.value("twitch_auth_token"), TOKEN)
                self.assertEqual(self.settings.value("proxy_password"), PASSWORD)
                if fault == "truncate":
                    self.assertEqual(self.stored(), {})  # no damaged copy left behind
                self.store.broken.clear()  # the next start succeeds
                self.assertEqual(self.window().twitch_token_input.text(), TOKEN)
                self.assertNotIn("S3CRET", self.file_text())

    def test_failed_store_never_writes_new_plain_text(self):
        self.use(BrokenCredentials("set"))
        window = self.window()
        window.twitch_token_input.setText(TOKEN)
        window.save_settings()
        self.assertEqual(window.get_config()["twitch_auth_token"], TOKEN)  # usable this session
        self.assertIn("was not saved", self.notice(window))
        self.assertNotIn("S3CRET", self.file_text())
        self.store.broken.clear()
        window.close()  # tries once more before giving up
        self.assertEqual(self.stored(), {"twitch_auth_token": TOKEN})
        self.warning.assert_not_called()

    def test_secret_lost_at_close_is_announced(self):
        self.use(BrokenCredentials("set"))
        window = self.window()
        window.twitch_token_input.setText(TOKEN)
        window.close()
        self.warning.assert_called_once()
        self.assertNotIn("S3CRET", str(self.warning.call_args))
        self.assertNotIn("S3CRET", self.file_text())

    def test_unreadable_store_does_not_delete_the_secret(self):
        window = self.window()
        window.twitch_token_input.setText(TOKEN)
        window.close()
        entries = self.store.entries
        self.use(BrokenCredentials("get")).entries = entries
        window = self.window()
        self.assertIn("could not be loaded", self.notice(window))
        self.store.broken.clear()
        window.close()
        self.assertEqual(self.stored(), {"twitch_auth_token": TOKEN})

    def test_missing_store_is_quiet_until_it_matters(self):
        fake = types.ModuleType("keyring")
        fake.get_keyring = lambda: MemoryCredentials()  # not a system store, so it is refused
        self.use(None)
        with patch.dict(sys.modules, {"keyring": fake}):
            with self.assertRaises(SecretStoreUnavailable):
                SecretStore().get("twitch_auth_token")
        with patch.dict(sys.modules, {"keyring": None}):  # import fails
            window = self.window()
            self.assertTrue(window._secret_notice.isHidden())
            window.twitch_token_input.setText(TOKEN)
            window.save_settings()
            self.assertIn("not installed", self.notice(window))
            window.twitch_token_input.clear()
            window.save_settings()
            self.assertTrue(window._secret_notice.isHidden())
            window.close()
        self.assertNotIn("S3CRET", self.file_text())

    def test_clearing_the_field_deletes_the_secret(self):
        self.old_version_settings()
        window = self.window()
        window.twitch_token_input.clear()
        window.save_settings()
        self.assertEqual(self.stored(), {"proxy_password": PASSWORD})
        window.close()
        self.assertEqual(self.window().twitch_token_input.text(), "")

    def test_clearing_works_on_plain_text_and_reports_failure(self):
        self.old_version_settings()
        self.use(BrokenCredentials("set"))
        window = self.window()
        window.twitch_token_input.clear()
        window.save_settings()
        self.assertFalse(self.settings.contains("twitch_auth_token"))
        window.close()
        self.store.broken.clear()
        window = self.window()
        self.store.broken.add("delete")
        window.proxy_password_input.clear()
        window.save_settings()
        self.assertIn("could not be deleted", self.notice(window))

    def test_changes_are_saved_without_closing(self):
        window = self.window()
        window.url_input.setText("twitch.tv/example")
        window.interval_spin.setValue(12)
        window.model_combo.setCurrentIndex((window.model_combo.currentIndex() + 1) % window.model_combo.count())
        window.vad_check.setChecked(False)
        window.twitch_token_input.setText(TOKEN)
        self.assertNotIn("twitch.tv/example", self.file_text())  # not on every keystroke
        self.wait_for(lambda: "twitch.tv/example" in self.file_text())
        self.assertEqual(self.settings.value("interval", type=int), 12)
        self.assertEqual(self.settings.value("model"), window.model_combo.currentText())
        self.assertFalse(self.settings.value("use_vad", type=bool))
        self.assertEqual(self.stored(), {"twitch_auth_token": TOKEN})

    def test_rapid_changes_are_saved_once(self):
        window = self.window()
        with patch.object(self.settings, "setValue", wraps=self.settings.setValue) as write:
            for value in range(2, 12):
                window.interval_spin.setValue(value)
                QTest.qWait(20)
            write.assert_not_called()
            self.wait_for(lambda: write.called)
            self.assertEqual([call.args for call in write.call_args_list if call.args[0] == "interval"],
                             [("interval", 11)])

    def test_loading_does_not_schedule_a_save(self):
        self.settings.setValue("url", "twitch.tv/example")
        self.settings.setValue("interval", 9)
        self.settings.setValue("proxy_enabled", True)
        self.settings.setValue("proxy_type", "HTTP")
        before = self.file_text()
        window = self.window()
        self.assertFalse(window._save_timer.isActive())
        QTest.qWait(1300)
        self.assertEqual(self.file_text(), before)

    def test_store_is_only_used_when_a_secret_changes(self):
        self.old_version_settings()
        window = self.window()
        self.store.calls.clear()
        window.interval_spin.setValue(9)
        window.save_settings()
        window.hide_english_check.setChecked(True)
        self.assertEqual(self.store.calls, [])
        window.twitch_token_input.setText("other")
        window.save_settings()
        self.assertEqual({name for _, name in self.store.calls}, {"twitch_auth_token"})
        self.store.calls.clear()
        window.close()
        self.assertEqual(self.store.calls, [])

    def test_failures_do_not_reveal_the_secret(self):
        log = io.StringIO()
        handler = logging.StreamHandler(log)
        root = logging.getLogger()
        level = root.level
        root.addHandler(handler)
        root.setLevel(logging.DEBUG)
        self.addCleanup(root.setLevel, level)
        self.addCleanup(root.removeHandler, handler)
        self.use(BrokenCredentials("set"))
        with contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
            self.old_version_settings()
            window = self.window()
            window.twitch_token_input.setText(TOKEN + "new")
            window.save_settings()
            window.close()
            try:
                SecretStore().set("twitch_auth_token", TOKEN)
            except SecretStoreError as exc:
                self.assertIsNone(exc.__context__)
                traceback.print_exc()
        self.assertIn("SecretStoreError", log.getvalue())
        self.assertNotIn("S3CRET", log.getvalue() + window_text(window))


def window_text(window):
    return window.status_bar.currentMessage() + window.debug_log_view.toPlainText() + repr(window._secret_problems)


if __name__ == "__main__":
    unittest.main()
