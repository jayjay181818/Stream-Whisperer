"""Exercise the caption overlay, minimal mode, clearing, and accessibility without the user's settings."""

import re
import unittest
from unittest.mock import patch

from gui_test_support import temporary_settings

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QMouseEvent, QTextFormat
from PySide6.QtTest import QTest
from shiboken6 import isValid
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
        if isValid(window):  # a closed window deletes itself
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


class OverlayTests(WindowTests):
    def test_overlay_moves_and_resizes_by_mouse(self):
        overlay = self.window().detached_window
        overlay.show()
        app.processEvents()
        self.assertTrue(overlay.resizer.grip.isVisible())
        start = overlay.geometry()
        body = overlay.centralWidget()
        drag(overlay.header_widget, QPoint(30, 10), QPoint(40, 20))
        self.assertEqual(overlay.geometry(), start.translated(40, 20))

        start = overlay.geometry()
        drag(body, QPoint(body.width() - 1, body.height() - 1), QPoint(60, 30))
        self.assertEqual(overlay.geometry(), start.adjusted(0, 0, 60, 30))
        start = overlay.geometry()
        drag(body, QPoint(1, 150), QPoint(-25, 0))
        self.assertEqual(overlay.geometry(), start.adjusted(-25, 0, 0, 0))
        drag(body, QPoint(1, 150), QPoint(5000, 0))
        self.assertGreaterEqual(overlay.width(), overlay.minimumWidth())
        self.assertEqual(overlay.geometry().right(), start.right(), "The opposite edge must stay put")

    def test_overlay_geometry_survives_a_restart(self):
        settings = temporary_settings()
        first = self.window(settings)
        first.toggle_detach_transcript()
        first.detached_window.setGeometry(140, 90, 520, 330)
        first.close()
        app.processEvents()
        settings.sync()
        again = self.window(settings)
        again.toggle_detach_transcript()
        self.assertEqual(again.detached_window.geometry(), QRect(140, 90, 520, 330))

    def test_overlay_from_a_missing_monitor_comes_back(self):
        settings = temporary_settings()
        settings.setValue("overlay_geometry", QRect(-9000, 5000, 500, 300))
        window = self.window(settings)
        window.toggle_detach_transcript()
        shown = window.detached_window.geometry()
        self.assertEqual((shown.width(), shown.height()), (500, 300))
        self.assertTrue(app.primaryScreen().availableGeometry().contains(shown))

    def test_restored_position_is_kept_only_while_its_title_strip_is_reachable(self):
        from gui.panels.frameless import reachable_geometry
        screens = [QRect(0, 0, 1920, 1040), QRect(1920, 0, 1280, 1000)]
        for kept in (QRect(2000, 100, 600, 400), QRect(-300, 50, 600, 400), QRect(1700, 900, 600, 400)):
            self.assertEqual(reachable_geometry(kept, screens), kept)
        for lost in (QRect(3300, 100, 600, 400), QRect(100, -300, 600, 400), QRect(100, 1035, 600, 400)):
            self.assertTrue(screens[0].contains(reachable_geometry(lost, screens)))
        self.assertEqual(reachable_geometry(QRect(5000, 0, 4000, 3000), screens), screens[0])

    def caption_pixels(self, display):
        """Size the first caption's words are drawn at, not just what the style sheet says."""
        display.ensurePolished()
        fragments = display.document().firstBlock().begin()
        sizes = []
        while not fragments.atEnd():
            sizes.append(fragments.fragment().charFormat())
            fragments += 1
        explicit = sizes[-1].font().pixelSize() if sizes[-1].hasProperty(QTextFormat.Property.FontPixelSize) else 0
        return explicit or display.document().defaultFont().pixelSize()

    def test_caption_size_applies_to_both_displays_and_is_remembered(self):
        settings = temporary_settings()
        window = self.window(settings)
        self.caption(window)
        self.assertEqual(self.caption_pixels(window.transcript_display), 14)
        window.toggle_detach_transcript()
        overlay = window.detached_window
        next(b for b in overlay.findChildren(QAbstractButton) if b.accessibleName() == "Larger captions").click()
        self.assertEqual(self.caption_pixels(overlay.transcript_display), 16)
        window.transcript_panel.caption_size_spin.setValue(30)
        self.assertEqual(self.caption_pixels(overlay.transcript_display), 30)
        overlay.transparency_slider.setValue(40)
        self.assertEqual(self.caption_pixels(overlay.transcript_display), 30)
        window.toggle_detach_transcript()
        self.assertEqual(self.caption_pixels(window.transcript_display), 30)
        window.set_caption_size(500)
        self.assertEqual(window.caption_px, 48)
        window.set_caption_size(26)
        window.close()

        again = self.window(settings)
        self.assertEqual(again.transcript_panel.caption_size_spin.value(), 26)
        again.toggle_detach_transcript()
        self.caption(again)
        self.assertEqual(self.caption_pixels(again.detached_window.transcript_display), 26)

    def test_damaged_saved_geometry_is_ignored(self):
        settings = temporary_settings()
        settings.setValue("overlay_geometry", "nonsense")
        self.assertEqual(self.window(settings).detached_window.width(), 600)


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


class DetachedLayoutTests(WindowTests):
    def test_controls_stay_where_they_were_while_detached(self):
        window = self.window()
        self.caption(window)
        app.processEvents()
        panel = window.transcript_panel
        rows = (panel.toolbar_widget, panel.action_row_widget)
        before = [row.geometry() for row in rows]
        window.toggle_detach_transcript()
        app.processEvents()
        self.assertEqual([row.geometry() for row in rows], before)
        self.assertTrue(panel.detached_notice.isVisible())
        self.assertGreater(panel.detached_notice.height(), 300)

        panel.reattach_btn.click()
        app.processEvents()
        self.assertFalse(window.is_transcript_detached)
        self.assertFalse(panel.detached_notice.isVisible())
        self.assertTrue(window.transcript_display.isVisible())
        self.assertEqual([row.geometry() for row in rows], before)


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
