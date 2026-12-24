"""Exercise the caption overlay, minimal mode, clearing, and accessibility without the user's settings."""

import re
import unittest
from unittest.mock import patch

from gui_test_support import temporary_settings

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QAbstractButton, QApplication, QComboBox, QLineEdit, QMessageBox, QSlider, QSpinBox, QTextEdit
)

from gui.main_window import MainWindow
from gui.style import build_stylesheet, detached_stylesheet, tokens

app = QApplication.instance() or QApplication([])
app.setStyleSheet(build_stylesheet())


def luminance(color):
    channels = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(first, second):
    low, high = sorted((luminance(first), luminance(second)))
    return (high + 0.05) / (low + 0.05)


class WindowTests(unittest.TestCase):
    def window(self, settings=None):
        window = MainWindow(settings=settings if settings is not None else temporary_settings())
        self.addCleanup(self.close, window)
        window.show()
        return window

    def close(self, window):
        window._save_warning = ""
        window.close()
        app.processEvents()

    def caption(self, window, text="Hello there"):
        window.on_transcript_ready(text, "12:00:05", "en")


class AccessibilityTests(WindowTests):
    def test_every_symbol_button_and_input_has_a_name(self):
        window = self.window()
        for root in (window, window.detached_window):
            for button in root.findChildren(QAbstractButton):
                if button.objectName().startswith("qt_") or re.search(r"[A-Za-z]{2}", button.text()):
                    continue
                self.assertRegex(button.accessibleName(), r"[A-Za-z]{3}", button.toolTip() or button.text())
            for kind in (QLineEdit, QComboBox, QSpinBox, QSlider, QTextEdit):
                for control in root.findChildren(kind):
                    if control.objectName().startswith("qt_"):
                        continue  # the line edit inside a spin box
                    self.assertRegex(control.accessibleName(), r"[A-Za-z]{3}", control.metaObject().className())

    def test_steppers_say_what_they_change(self):
        names = {b.accessibleName() for b in self.window().settings_panel.findChildren(QAbstractButton)}
        for setting in ("interval", "beam size", "best of"):
            self.assertLessEqual({f"Increase {setting}", f"Decrease {setting}"}, names)

    def test_text_colors_meet_wcag_aa(self):
        t = tokens
        pairs = [(t.TRANSCRIPT_TIMESTAMP, t.BG_TRANSCRIPT), (t.LANG_BADGE_TEXT, t.BG_TRANSCRIPT),
                 (t.TEXT_DISABLED, t.BG_SURFACE), (t.TEXT_DISABLED, t.BG_WINDOW),
                 (t.ACCENT_HOVER, t.ACCENT_MUTED), (t.TEXT, t.ACCENT_MUTED), (t.TEXT_ON_ACCENT, t.ACCENT_PRESSED)]
        pairs += [(t.TEXT_MUTED, bg) for bg in (t.BG_WINDOW, t.BG_SURFACE, t.BG_RAISED, t.BG_HOVER, t.BG_TRANSCRIPT)]
        pairs += [(text, bg) for text in (t.TEXT, t.TEXT_SECONDARY)
                  for bg in (t.BG_WINDOW, t.BG_SURFACE, t.BG_RAISED, t.BG_HOVER, t.BG_PRESSED)]
        pairs += [(color, t.BG_TRANSCRIPT) for color in t.NON_ENGLISH_COLORS.values()]
        pairs += [(t.TEXT, t.perf_color(score)) for score in (100, 60, 10)]
        for text, background in pairs:
            with self.subTest(text=text, background=background):
                self.assertGreaterEqual(contrast(text, background), 4.5)

    def test_filled_buttons_meet_wcag_aa_in_every_state(self):
        rules = re.findall(r'QPushButton\[(accent|danger)="true"\](:\w+)? \{(.*?)\}', build_stylesheet(), re.S)
        self.assertEqual(len(rules), 8)
        for kind, state, body in rules:
            background = re.search(r"background-color: (#\w{6})", body).group(1)
            text = re.search(r"[^-]color: (#\w{6})", body)
            with self.subTest(button=kind, state=state or "normal"):
                self.assertGreaterEqual(contrast(text.group(1) if text else tokens.TEXT_ON_ACCENT, background), 4.5)


def drag(widget, start, moved):
    """Drag with real events; the offscreen platform has no system move, so the fallback runs."""
    origin = QPointF(widget.mapToGlobal(start))
    left, none = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton
    offset = QPointF(moved)
    for kind, delta, button, buttons in (
            (QEvent.Type.MouseButtonPress, QPointF(), left, left),
            (QEvent.Type.MouseMove, offset, none, left),
            (QEvent.Type.MouseButtonRelease, offset, left, none)):
        QApplication.sendEvent(widget, QMouseEvent(
            kind, QPointF(start) + delta, origin + delta, button, buttons, Qt.KeyboardModifier.NoModifier))
    app.processEvents()


class MinimalModeTests(WindowTests):
    def test_minimal_mode_can_be_dragged_resized_and_left_with_a_button(self):
        window = self.window()
        full_size = window.size()
        window.enter_minimal_mode()
        app.processEvents()
        panel = window.transcript_panel
        self.assertTrue(panel.exit_minimal_btn.isVisible())
        self.assertEqual((window.width(), window.height()), (600, 400))

        before = window.pos()
        drag(panel.minimal_bar, QPoint(20, 10), QPoint(35, 25))
        self.assertEqual(window.pos() - before, QPoint(35, 25))
        body = window.centralWidget()
        drag(body, QPoint(body.width() - 2, body.height() // 2), QPoint(50, 0))
        self.assertEqual(window.width(), 650)

        panel.exit_minimal_btn.click()
        app.processEvents()
        self.assertFalse(window.is_minimal_mode)
        self.assertFalse(panel.minimal_bar.isVisible())
        self.assertTrue(window.connection_bar.isVisible())
        self.assertEqual(window.size(), full_size)
        self.assertEqual((window.minimumWidth(), window.minimumHeight()), (720, 550))
        drag(body, QPoint(body.width() - 2, body.height() // 2), QPoint(50, 0))
        self.assertEqual(window.size(), full_size, "The full window must only resize from its own frame")

    def test_minimal_mode_brings_detached_captions_back(self):
        window = self.window()
        self.caption(window, "Do not lose me")
        window.toggle_detach_transcript()
        window.enter_minimal_mode()
        self.assertFalse(window.is_transcript_detached)
        self.assertFalse(window.detached_window.isVisible())
        self.assertTrue(window.transcript_display.isVisible())
        self.assertIn("Do not lose me", window.transcript_display.toPlainText())


class ClearTests(WindowTests):
    def test_clear_asks_first_and_captions_keep_arriving(self):
        window = self.window()
        self.caption(window)
        with patch.object(QMessageBox, "exec", side_effect=AssertionError("modal dialog")), \
                patch.object(QMessageBox, "warning", side_effect=AssertionError("modal dialog")):
            window.clear_btn.click()
            self.assertEqual(len(window.transcript_data), 1, "Clear erased captions without asking")
            self.assertTrue(window.clear_bar.isVisible())
            self.assertIsNone(app.activeModalWidget())
            self.caption(window, "Still arriving")
            self.assertIn("Still arriving", window.transcript_display.toPlainText())

            window.transcript_panel.clear_cancel_btn.click()
            self.assertFalse(window.clear_bar.isVisible())
            self.assertEqual(len(window.transcript_data), 2)

            window._save_warning = "disk full"
            window.clear_btn.click()
            self.assertIn("Auto-save failed", window.transcript_panel.clear_question_label.text())
            window.transcript_panel.clear_confirm_btn.click()
        self.assertEqual(window.transcript_data, [])
        self.assertEqual(window.all_transcript_entries, [])
        self.assertEqual(window.transcript_display.toPlainText(), "")
        self.assertFalse(window.clear_bar.isVisible())

    def test_clear_without_captions_does_not_ask(self):
        window = self.window()
        window.clear_btn.click()
        self.assertFalse(window.clear_bar.isVisible())


if __name__ == "__main__":
    unittest.main(verbosity=2)
