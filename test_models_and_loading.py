"""Models, languages and model downloads. No GPU, network, real models or user settings."""

import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from gui_test_support import temporary_settings

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import translator
from core import model_download
from core.retry_policy import PermanentStreamError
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

    def select_model(self, window, name, backend=""):
        labels = [window.model_combo.itemText(i) for i in range(window.model_combo.count())]
        window.model_combo.setCurrentText(next(label for label in labels if label.startswith(f"{name} ({backend}")))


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


def digest(data):
    """Compared instead of the data, so a failure stays readable."""
    return hashlib.sha256(data).hexdigest()


class FakeHub(BaseHTTPRequestHandler):
    """Enough of huggingface.co for one repo. The weights pause halfway until `gate` is set."""
    protocol_version = "HTTP/1.1"
    COMMIT = "a" * 40
    FILES = {"config.json": b"{}", "tokenizer.json": b"{}", "vocabulary.txt": b"words",
             "model.bin": os.urandom(44 << 20), "README.md": b"not needed"}
    SIZES = {name: len(body) for name, body in FILES.items()}
    LFS = {"model.bin": {"lfs": {"size": len(FILES["model.bin"]), "sha256": digest(FILES["model.bin"]),
                                 "pointerSize": 134}}}

    def do_GET(self):
        path = self.path.split("?")[0]
        name = path.rsplit("/", 1)[-1]
        if path.startswith("/api/models/"):
            body, kind = json.dumps({
                "id": "Systran/faster-whisper-tiny", "sha": self.COMMIT, "private": False, "disabled": False,
                "gated": False, "downloads": 0, "likes": 0, "tags": [],
                "siblings": [{"rfilename": n, "size": size, "blobId": f"blob-{n}",
                              **self.LFS.get(n, {})} for n, size in self.SIZES.items()],
            }).encode(), "application/json"
        elif name in self.FILES:
            body, kind = self.FILES[name], "application/octet-stream"
        else:
            self.send_error(404)
            return
        asked = self.headers.get("Range")
        start = int(re.match(r"bytes=(\d+)-", asked)[1]) if asked else 0
        self.server.requests.append((name, start))
        self.send_response(206 if start else 200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body) - start))
        if start:
            self.send_header("Content-Range", f"bytes {start}-{len(body) - 1}/{len(body)}")
        self.end_headers()
        half = max(start, len(body) // 2) if name == "model.bin" else len(body)
        try:
            self.wfile.write(body[start:half])
            self.wfile.flush()
            if half < len(body) and self.server.drops:
                self.server.drops -= 1
                self.close_connection = True
            elif half < len(body) and self.server.gate.wait(20):
                self.wfile.write(body[half:])
        except OSError:
            pass  # the client was cancelled

    def log_message(self, *args):
        pass


class HubServer(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        pass  # cancelled clients drop their connections


class Downloads(WindowCase):
    def setUp(self):
        self.hub = HubServer(("127.0.0.1", 0), FakeHub)
        self.hub.requests, self.hub.gate, self.hub.drops = [], threading.Event(), 0
        threading.Thread(target=self.hub.serve_forever, daemon=True).start()
        self.addCleanup(self.hub.server_close)
        self.addCleanup(self.hub.shutdown)
        self.addCleanup(self.hub.gate.set)
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.cache = folder.name
        self.url = f"http://127.0.0.1:{self.hub.server_port}"
        self.built = []

        def build(identifier, **options):
            self.built.append(digest(Path(identifier, "model.bin").read_bytes()))
            return Mock()

        for patcher in (
            patch.dict(os.environ, HF_ENDPOINT=self.url, HF_HUB_CACHE=self.cache, XDG_CACHE_HOME=self.cache),
            patch("huggingface_hub.constants.HF_HUB_CACHE", self.cache),
            patch("gui.audio_worker.shutil.which", return_value="ffmpeg"),
            patch("core.utils.import_faster_whisper", return_value=SimpleNamespace(WhisperModel=build)),
            patch.object(AudioWorker, "open_stream_with_proxy", side_effect=PermanentStreamError("test over")),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def start(self):
        window = self.window(url="sample.wav")
        self.select_model(window, "tiny", "Faster")
        window.device_combo.addItem("cpu")
        window.device_combo.setCurrentText("cpu")
        window.direct_url_check.setChecked(True)
        window.vad_check.setChecked(False)
        window.show()
        window.start_transcription()
        self.addCleanup(lambda: window.audio_worker and window.audio_worker.wait(5000))
        return window

    def start_and_wait_halfway(self):
        window = self.start()
        text = "Downloading model tiny: 23 of 46 MB"
        self.assertTrue(spin_until(lambda: text in window.status_label.text(), 25), window.status_label.text())
        self.assertTrue(40 <= window.progress_bar.value() <= 55, window.progress_bar.value())
        return window

    def test_stop_cancels_and_the_next_start_resumes(self):
        window = self.start_and_wait_halfway()
        begun = time.monotonic()
        window.stop_btn.click()
        self.assertTrue(spin_until(lambda: window.audio_worker is None))
        self.assertLess(time.monotonic() - begun, 3)
        self.assertEqual(window.status_label.text(), "Stopped")
        self.assertEqual(self.built, [])
        self.assertIsNone(model_download._cached_snapshot("Systran/faster-whisper-tiny", self.cache))
        self.assertEqual(len(self.partial_files()), 1)

        self.hub.gate.set()
        window.start_transcription()
        self.assertTrue(spin_until(lambda: window.audio_worker is None, 15))
        self.assertEqual(self.built, [digest(FakeHub.FILES["model.bin"])], window.debug_log_view.toPlainText())
        self.assertGreater(max(start for name, start in self.hub.requests if name == "model.bin"), 0)
        self.assertEqual(self.partial_files(), [])

        self.hub.requests.clear()  # a complete model needs no network
        window.start_transcription()
        self.assertTrue(spin_until(lambda: window.audio_worker is None))
        self.assertEqual((len(self.built), self.hub.requests), (2, []))

    def partial_files(self):
        return [path for path in Path(self.cache).rglob("*") if path.suffix in (".incomplete", ".part")]

    def fetch(self):
        return model_download.fetch_faster_whisper("tiny", lambda: False, lambda *_: None)

    def test_dropped_connection_continues_by_itself(self):
        self.hub.gate.set()
        self.hub.drops = 1
        path = self.fetch()
        starts = [start for name, start in self.hub.requests if name == "model.bin"]
        self.assertEqual((len(starts), starts[0]), (2, 0))
        self.assertGreater(starts[1], 0)
        self.assertEqual(digest(Path(path, "model.bin").read_bytes()), digest(FakeHub.FILES["model.bin"]))

    def test_damaged_download_is_thrown_away(self):
        self.hub.gate.set()
        blobs = Path(self.cache, "models--Systran--faster-whisper-tiny", "blobs")
        blobs.mkdir(parents=True)
        Path(blobs, digest(FakeHub.FILES["model.bin"]) + ".incomplete").write_bytes(b"wrong")
        with self.assertRaisesRegex(ConnectionError, "damaged"):
            self.fetch()
        self.assertEqual(self.partial_files(), [])
        self.assertTrue(Path(self.fetch(), "model.bin").is_file())

    def test_library_accepts_the_folder(self):
        """faster-whisper and older app versions look the model up through huggingface_hub."""
        from faster_whisper.utils import download_model

        self.hub.gate.set()
        path = self.fetch()
        found = download_model("tiny", local_files_only=True, cache_dir=self.cache)
        self.assertTrue(os.path.samefile(path, found))

    def test_closing_cancels_the_download(self):
        window = self.start_and_wait_halfway()
        worker = window.audio_worker
        window.close()
        self.assertFalse(window.isVisible())
        self.assertTrue(spin_until(worker.isFinished, 3))
        self.assertEqual(self.built, [])

    def test_failed_download_is_reported(self):
        with patch.dict(os.environ, HF_ENDPOINT="http://127.0.0.1:9"):
            window = self.start()
            self.assertTrue(spin_until(lambda: window.audio_worker is None, 25))
        self.assertIn("Model download failed", window.status_label.text())
        self.assertEqual(self.built, [])

    def test_full_disk_is_explained_before_downloading(self):
        # The child process looks at the real disk, so ask for more than any disk holds.
        with patch.dict(FakeHub.SIZES, {"model.bin": 10**18}):
            window = self.start()
            self.assertTrue(spin_until(lambda: window.audio_worker is None, 25))
        self.assertIn("Not enough disk space", window.status_label.text())
        self.assertNotIn("model.bin", [name for name, _ in self.hub.requests])

    def test_command_line_shows_progress(self):
        self.hub.gate.set()
        shown = io.StringIO()
        with redirect_stderr(shown):
            translator.setup_models("tiny", {"model_id": "tiny", "device": "cpu"}, use_vad=False)
        self.assertIn("Downloading model tiny: ", shown.getvalue())
        self.assertEqual(self.built, [digest(FakeHub.FILES["model.bin"])])

    def test_openai_checkpoint_resumes_and_is_checked(self):
        self.hub.gate.set()
        data = FakeHub.FILES["model.bin"]
        folder = Path(self.cache, "whisper")

        def fetch(digest):
            whisper = SimpleNamespace(_MODELS={"tiny": f"{self.url}/{digest}/model.bin"})
            model_download.fetch_openai_whisper("tiny", whisper, lambda: False, lambda *_: None)

        with self.assertRaisesRegex(ConnectionError, "damaged"):
            fetch("0" * 64)
        self.assertEqual([path for path in folder.iterdir() if path.suffix != ".lock"], [])
        Path(folder, "model.bin.part").write_bytes(data[:1000])
        fetch(hashlib.sha256(data).hexdigest())
        self.assertIn(("model.bin", 1000), self.hub.requests)
        self.assertEqual(digest(Path(folder, "model.bin").read_bytes()), digest(data))


CLOSE_DURING_LOAD = """
import time
from unittest.mock import Mock, patch
from gui_test_support import temporary_settings
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from gui.audio_worker import AudioWorker
from gui.main_window import MainWindow

app = QApplication([])
events = []
def slow_load(*args, **kwargs):
    events.append("loading")
    time.sleep(1.5)
    events.append("loaded")
    return Mock(), "cpu"

def close():
    if "loading" not in events:
        QTimer.singleShot(20, close)
        return
    begun = time.monotonic()
    window.close()
    assert not window.isVisible() and time.monotonic() - begun < 0.5
    assert settings.value("url") == "sample.wav"  # a new window opened now finds the settings
    events.append("hidden")

with patch("gui.audio_worker.load_faster_whisper_model", slow_load), \\
        patch("gui.audio_worker.shutil.which", return_value="ffmpeg"), \\
        patch.object(AudioWorker, "open_stream_with_proxy") as opened:
    settings = temporary_settings()
    window = MainWindow(settings=settings)
    window.url_input.setText("sample.wav")
    window.direct_url_check.setChecked(True)
    window.model_combo.addItem("tiny (Faster-Whisper)")
    window.model_combo.setCurrentText("tiny (Faster-Whisper)")
    window.show()
    window.start_transcription()
    close()
    code = app.exec()
assert events == ["loading", "hidden", "loaded"], events
opened.assert_not_called()
print("clean exit", code)
"""


class ClosingDuringLoad(unittest.TestCase):
    def test_window_leaves_at_once_and_the_process_exits(self):
        result = subprocess.run([sys.executable, "-c", CLOSE_DURING_LOAD], capture_output=True, text=True,
                                timeout=15, cwd=Path(__file__).parent)
        self.assertEqual((result.returncode, result.stdout.strip()), (0, "clean exit 0"), result.stderr)


if __name__ == "__main__":
    unittest.main()
