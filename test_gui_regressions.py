"""Offscreen checks for restoring preferences and operating the two transcript views."""

import tempfile
import unittest
from pathlib import Path
from threading import Event, get_ident
from unittest.mock import patch

from gui_test_support import temporary_settings
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from gui.main_window import MainWindow


class GuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def window(self, settings=None):
        window = MainWindow(settings=settings if settings is not None else temporary_settings())
        self.addCleanup(window.close)
        window.show()
        self.app.processEvents()
        return window

    def test_restore_is_read_only_and_preserves_nondefaults(self):
        settings = temporary_settings()
        folder = Path(settings.fileName()).parent / "not-yet-created"
        values = {
            "language_display_mode": "Both Languages", "hide_native_english_messages": True,
            "enable_dual_processing": False, "twitch_low_latency": False, "lock_language": True,
            "streaming_mode": True, "save_transcripts": True, "transcript_folder": str(folder),
            "transcript_format": "json", "save_logs": True, "log_folder": str(folder / "logs"),
            "log_level": "DEBUG",
        }
        for key, value in values.items():
            settings.setValue(key, value)
        settings.sync()
        before = Path(settings.fileName()).read_bytes()
        window = self.window(settings)
        settings.sync()
        self.assertEqual(before, Path(settings.fileName()).read_bytes())
        self.assertFalse(folder.exists())
        config = window.get_config()
        for key in ("save_transcripts", "transcript_folder", "transcript_format", "save_logs",
                    "log_folder", "log_level", "twitch_low_latency", "lock_language", "streaming_mode"):
            self.assertEqual(config[key], values[key], key)
        self.assertFalse(window.dual_processing_check.isChecked())
        self.assertEqual(window.language_display_combo.currentText(), "Both Languages")

    def test_decode_controls_round_trip(self):
        settings = temporary_settings()
        window = self.window(settings)
        window.task_combo.setCurrentText("transcribe")
        window.interval_spin.setValue(11)
        window.quality_combo.setCurrentText("best")
        window.beam_spin.setValue(0)
        window.best_spin.setValue(3)
        window.vad_check.setChecked(False)
        window.direct_url_check.setChecked(True)
        window.save_settings()
        restored = self.window(settings).get_config()
        for key in ("task", "interval", "preferred_quality", "beam_size", "best_of", "use_vad", "direct_url"):
            self.assertEqual(restored[key], window.get_config()[key], key)

    def test_folder_typing_has_no_filesystem_side_effects(self):
        window = self.window()
        with tempfile.TemporaryDirectory() as root:
            for field, toggle in [(window.transcript_folder_input, window.save_transcripts_check),
                                  (window.log_folder_input, window.save_logs_check)]:
                field.setText(root)
                toggle.setChecked(True)
                field.setText(str(Path(root) / "p"))
                field.setText(str(Path(root) / "partial"))
                field.editingFinished.emit()
                self.assertFalse((Path(root) / "p").exists())

    def test_proxy_check_is_off_thread_and_does_not_echo_errors(self):
        window = self.window()
        window.proxy_enabled_check.setChecked(True)
        window.proxy_type_combo.setCurrentText("SOCKS5")
        window.proxy_host_input.setText("localhost")
        window.proxy_username_input.setText("example")
        window.proxy_password_input.setText("synthetic/#?")
        release = Event()
        thread_ids = []

        def fail(url):
            thread_ids.append(get_ident())
            release.wait(1)
            raise OSError(url)

        with patch("gui.main_window.check_proxy_connection", side_effect=fail) as check:
            window.proxy_test_btn.click()
            self.assertFalse(window.proxy_test_btn.isEnabled())
            release.set()
            for _ in range(100):
                QTest.qWait(10)
                if window.proxy_test_btn.isEnabled():
                    break
        self.assertTrue(window.proxy_test_btn.isEnabled())
        self.assertNotEqual(thread_ids, [get_ident()])
        self.assertIn("socks5://example:synthetic%2F%23%3F@", check.call_args.args[0])
        self.assertIn("failed", window.proxy_status_label.text())
        self.assertNotIn("synthetic", window.proxy_status_label.text())

    def test_overlay_follows_and_reattaches_on_close(self):
        window = self.window()
        for index in range(160):
            window.on_transcript_ready(f"caption {index}", "09:00:00", "es")
        window.detach_btn.click()
        overlay = window.detached_window
        self.app.processEvents()
        bar = overlay.transcript_display.verticalScrollBar()
        self.assertGreater(bar.maximum(), 0)
        self.assertEqual(bar.value(), bar.maximum())
        window.on_transcript_ready("new " * 150, "09:00:01", "es")
        self.app.processEvents()
        self.assertEqual(bar.value(), bar.maximum())
        bar.setValue(0)
        window.on_transcript_ready("last line", "09:00:02", "es")
        self.assertEqual(bar.value(), 0)
        overlay.close_btn.click()
        self.app.processEvents()
        self.assertFalse(window.is_transcript_detached)
        self.assertTrue(window.transcript_display.isVisible())
        self.assertIn("last line", window.transcript_display.toPlainText())
        bar = window.transcript_display.verticalScrollBar()
        self.assertEqual(bar.value(), bar.maximum())

    def test_minimal_mode_remains_a_quit_window(self):
        window = self.window()
        for _ in range(2):
            window.toggle_minimal_mode()
            self.assertTrue(window.testAttribute(Qt.WidgetAttribute.WA_QuitOnClose))

    def test_panels_survive_multiple_animation_cycles(self):
        window = self.window()
        for visible in [True, False, True, False]:
            window.show_filters_btn.click()
            QTest.qWait(300)
            self.assertEqual(window.advanced_filters_widget.isVisible(), visible)
        window.toggle_detach_transcript()
        overlay = window.detached_window
        for visible in [True, False, True, False]:
            overlay.toggle_search()
            QTest.qWait(250)
            self.assertEqual(overlay.search_widget.maximumHeight() > 0, visible)

    def test_search_keeps_formatting_and_finds_unicode(self):
        window = self.window()
        window.non_english_color_combo.setCurrentIndex(1)
        for i in range(160):
            window.on_transcript_ready("😀 target" if i == 150 else "text", "09:00:00", "es")
        display = window.transcript_display
        before = display.toHtml()
        display.verticalScrollBar().setValue(0)
        window.main_search_input.setText("target")
        self.assertEqual(len(window.main_search_matches), 1)
        self.assertGreater(display.verticalScrollBar().value(), 0)
        selections = display.extraSelections()
        self.assertEqual(selections[0].cursor.selectedText(), "target")
        window.main_search_input.clear()
        self.assertEqual(display.toHtml(), before)
        self.assertEqual(window.main_search_matches, [])


if __name__ == "__main__":
    unittest.main()
