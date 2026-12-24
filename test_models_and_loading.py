"""Models, languages and model downloads. No GPU, network, real models or user settings."""

import io
import sys
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from gui_test_support import temporary_settings

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import translator
from core.whisper_options import LANGUAGES, WHISPER_MODELS, model_problem, resolve_language
from gui.audio_worker import AudioWorker
from gui.main_window import MainWindow

app = QApplication.instance() or QApplication([])


def spin_until(condition, seconds=10):
    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)
    return condition()


def parse(*args, faster=True):
    """Run the CLI parser; returns (exit code or None, main() options, printed text)."""
    out = io.StringIO()
    argv = ["translator.py", "sample", *(["--use_faster_whisper"] if faster else []), *args]
    with patch.object(sys, "argv", argv), patch("translator.main", return_value=0) as main, \
            patch("translator.is_openai_whisper_available", return_value=True), \
            redirect_stdout(out), redirect_stderr(out):
        try:
            translator.cli()
        except SystemExit as exc:
            return exc.code, None, out.getvalue()
    return None, main.call_args.kwargs, out.getvalue()


class WindowCase(unittest.TestCase):
    def window(self, **saved):
        settings = temporary_settings()
        for key, value in saved.items():
            settings.setValue(key, value)
        window = MainWindow(settings=settings)
        self.addCleanup(window.deleteLater)
        return window

    def select_model(self, window, name):
        labels = [window.model_combo.itemText(i) for i in range(window.model_combo.count())]
        window.model_combo.setCurrentText(next(label for label in labels if label.startswith(name + " (")))


class Models(WindowCase):
    def test_every_offered_model_exists_in_faster_whisper(self):
        from faster_whisper.utils import available_models

        window = self.window()
        offered = window.model_manager.available_models["faster_whisper"]
        self.assertLessEqual(set(offered), set(available_models()))
        for name in ("base", "base.en", "large-v2", "large-v3-turbo", "turbo", "distil-small.en",
                     "distil-medium.en", "distil-large-v2", "distil-large-v3", "distil-large-v3.5"):
            self.assertIn(name, offered)
        self.assertFalse([name for name in WHISPER_MODELS if name.startswith("distil")])

    def test_saved_models_still_load(self):
        for name in ("tiny", "tiny.en", "small", "small.en", "medium", "medium.en", "large", "large-v3"):
            window = self.window()
            label = next(text for text in window.model_manager.get_available_model_list()
                         if text.startswith(name + " ("))
            self.assertEqual(self.window(model=label).get_config()["model"], name)

    def test_window_refuses_untranslated_captions(self):
        window = self.window(url="sample.wav", task="translate")
        self.select_model(window, "large-v3-turbo")
        self.assertFalse(window.model_note_label.isHidden())
        self.assertIn("can't translate", window.model_note_label.text())
        with patch("gui.main_window.QMessageBox.warning") as warning, \
                patch("gui.main_window.AudioWorker") as worker:
            window.start_transcription()
        worker.assert_not_called()
        self.assertIn("can't translate", warning.call_args.args[2])

        window.task_combo.setCurrentText("transcribe")
        self.assertTrue(window.model_note_label.isHidden())
        window.task_combo.setCurrentText("translate")
        self.select_model(window, "distil-large-v3")
        self.assertIn("only understands English", window.model_note_label.text())
        self.select_model(window, "medium")
        self.assertTrue(window.model_note_label.isHidden())

    def test_worker_refuses_untranslated_captions(self):
        worker = AudioWorker({"url": "sample.wav", "direct_url": True, "model": "turbo", "task": "translate"})
        with patch.object(worker, "_load_model") as load, self.assertRaisesRegex(ValueError, "can't translate"):
            worker._establish_connection()
        load.assert_not_called()

    def test_command_line_says_what_a_model_cannot_do(self):
        code, _, text = parse("--model", "turbo")  # translate is the default task
        self.assertEqual(code, 2)
        self.assertIn("can't translate", text)
        self.assertEqual(parse("--model", "turbo", "--task", "transcribe")[1]["model"], "turbo")

        code, options, text = parse("--model", "distil-large-v3")
        self.assertIsNone(code)
        self.assertIn("only understands English", text)
        self.assertEqual((options["language"], options["task"]), ("en", "transcribe"))
        self.assertEqual(parse("--model", "distil-large-v3", "--language", "ja")[0], 2)

        code, _, text = parse("--model", "distil-large-v3", faster=False)
        self.assertEqual(code, 2)
        self.assertIn("needs faster-whisper", text)
        # A local model folder isn't limited by the unused --model value.
        self.assertIsNone(parse("--model", "turbo", "--faster_whisper_model_path", "folder")[0])


class Languages(WindowCase):
    def test_list_matches_whisper(self):
        from faster_whisper.tokenizer import _LANGUAGE_CODES

        self.assertEqual(set(LANGUAGES), set(_LANGUAGE_CODES))
        combo = self.window().language_combo
        codes = [combo.itemData(i) for i in range(combo.count()) if combo.itemData(i)]
        self.assertEqual(codes[:10], ["auto", "en", "es", "fr", "de", "it", "pt", "ru", "ja", "ko"])
        self.assertEqual(sorted(codes[1:]), sorted(LANGUAGES))
        self.assertEqual(combo.itemText(8), "Japanese (ja)")

    def test_saved_codes_load_and_are_saved_as_codes(self):
        for code in ("auto", "en", "ko", "uk"):
            window = self.window(language=code)
            self.assertEqual(window.get_config()["language"], None if code == "auto" else code)
            window.save_settings()
            self.assertEqual(window.settings.value("language"), code)
        self.assertIsNone(self.window(language="gibberish").get_config()["language"])

    def test_typing_finds_a_language(self):
        window = self.window(language="fr")
        combo = window.language_combo
        for typed, expected in (("ukrain", "uk"), ("Welsh", "cy"), ("ja", "ja"), ("zzz", "ja")):
            combo.lineEdit().selectAll()
            QTest.keyClicks(combo.lineEdit(), typed)
            QTest.keyClick(combo.lineEdit(), Qt.Key.Key_Return)
            self.assertEqual(combo.language(), expected, typed)
        combo.completer().setCompletionPrefix("ish")
        self.assertGreater(combo.completer().completionCount(), 3)

    def test_command_line_language(self):
        for value, code in (("Ukrainian", "uk"), ("JA", "ja"), ("mandarin", "zh"), ("auto", None)):
            self.assertEqual(parse("--language", value, "--model", "small")[1]["language"], code)
        for faster in (True, False):
            code, _, text = parse("--language", "xx", faster=faster)
            self.assertEqual(code, 2)
            self.assertIn("Unknown language", text)
        self.assertEqual(resolve_language("Haitian Creole (ht)"), "ht")
        self.assertIn("Cantonese", model_problem("small", "transcribe", "yue"))
        self.assertIsNone(model_problem("large-v3", "translate", "yue"))


if __name__ == "__main__":
    unittest.main()
