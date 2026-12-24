"""Run real Qt workers and event loops with controlled, offline inputs."""

import io
import subprocess
import sys
import threading
import time
import unittest
from unittest.mock import Mock, patch

from gui_test_support import temporary_settings
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

from core.audio_reader import PcmReader, SAMPLE_RATE
from core.process_manager import ProcessManager
from core.retry_policy import OfflineRetryPolicy, PermanentStreamError, StreamUnavailableError
from core.stream_source import StreamAudio, is_recording, open_stream_audio
from gui.audio_worker import AudioWorker
from gui.main_window import MainWindow


def until(condition, seconds=3):
    """Dispatch normal queued connections until a condition is satisfied."""
    loop = QEventLoop()
    poll = QTimer()
    poll.timeout.connect(lambda: loop.quit() if condition() else None)
    poll.start(10)
    timeout = QTimer()
    timeout.setSingleShot(True)
    timeout.timeout.connect(loop.quit)
    timeout.start(int(seconds * 1000))
    if not condition():
        loop.exec()
    assert condition(), "Timed out while dispatching Qt events"


class SessionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        ffmpeg = patch("gui.audio_worker.shutil.which", return_value="ffmpeg")
        ffmpeg.start()
        self.addCleanup(ffmpeg.stop)
        self.window = MainWindow(settings=temporary_settings())
        self.window.url_input.setText("twitch.tv/sample")
        self.window.show()
        self.release = threading.Event()
        self.started = threading.Event()
        self.failures = []
        self.previous_hook = sys.excepthook
        sys.excepthook = lambda *args: self.failures.append(args[1])

    def tearDown(self):
        try:
            self.release.set()
            worker = self.window.audio_worker
            if worker is not None:
                worker.stop_processing()
                self.assertTrue(worker.wait(3000))
                until(lambda: self.window.audio_worker is None)
            try:
                with patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Discard):
                    self.window.close()
            except RuntimeError:
                pass  # Already deleted by the close test.
            self.assertFalse(self.failures, self.failures)
        finally:
            sys.excepthook = self.previous_hook

    def blocked_attempt(self):
        self.started.set()
        self.release.wait(4)
        return False

    def test_stop_does_not_block_or_replace_a_busy_thread(self):
        w = self.window
        with patch.object(AudioWorker, "_establish_connection", side_effect=self.blocked_attempt):
            w.connect_btn.click()
            until(self.started.is_set)
            first = w.audio_worker
            start = time.monotonic()
            w.stop_btn.click()
            self.assertLess(time.monotonic() - start, 0.5)
            self.assertFalse(w.connect_btn.isEnabled())
            w.start_transcription()
            w.force_reconnect()
            self.assertIs(w.audio_worker, first)
            self.release.set()
            until(lambda: w.audio_worker is None)
            self.assertFalse(first.isRunning())
            self.assertTrue(w.connect_btn.isEnabled())
            self.assertFalse(w.stop_btn.isEnabled())
            w.auto_reconnect_check.setChecked(False)
            w.connect_btn.click()
            self.assertIsNot(w.audio_worker, first)
            until(lambda: w.audio_worker is None)
            self.assertTrue(w.connect_btn.isEnabled())

    def test_task_change_applies_to_next_session(self):
        w = self.window
        w.task_combo.setCurrentText("translate")
        with patch.object(AudioWorker, "_establish_connection", side_effect=self.blocked_attempt):
            w.connect_btn.click()
            until(self.started.is_set)
            w.task_combo.setCurrentText("transcribe")
            self.assertIn("next time", w.status_bar.currentMessage())
            w.on_transcript_ready("Hello", "12:00:01", "es", "Hola", "Hello", 0.92, 1, 2)
            self.assertEqual(w.all_transcript_entries[-1]["task_mode"], "translate")
            self.assertEqual(w.transcript_data[-1]["original_text"], "Hola")
            w.stop_btn.click()
            self.release.set()
            until(lambda: w.audio_worker is None)

    def test_close_is_deferred_until_finished(self):
        w = self.window
        deleted = []
        w.destroyed.connect(lambda: deleted.append(True))
        with patch.object(AudioWorker, "_establish_connection", side_effect=self.blocked_attempt):
            w.connect_btn.click()
            until(self.started.is_set)
            worker = w.audio_worker
            self.assertFalse(w.close())
            self.assertTrue(worker.isRunning())
            self.assertTrue(worker.should_stop)
            self.assertTrue(w.isVisible())
            self.release.set()
            until(lambda: deleted)
            self.assertFalse(worker.isRunning())

    def test_force_during_retry_and_success_have_no_dialog(self):
        w = self.window
        statuses = []
        attempts = []

        def attempt(worker):
            attempts.append(1)
            if len(attempts) == 1:
                raise ConnectionError("short outage")
            worker._connected()
            worker.auto_reconnect_enabled = False
            return False

        with patch.object(AudioWorker, "_establish_connection", attempt), \
                patch.object(QMessageBox, "critical") as error, patch.object(QMessageBox, "information") as info:
            w.connect_btn.click()
            worker = w.audio_worker
            worker.stream_status_changed.connect(statuses.append)
            until(lambda: worker.is_reconnecting)
            self.assertTrue(w.force_reconnect_btn.isEnabled())
            w.force_reconnect_btn.click()
            until(lambda: w.audio_worker is None)
            self.assertEqual(len(attempts), 2)
            self.assertTrue(worker.retry_policy.has_connected)
            self.assertTrue(w.connect_btn.isEnabled())
            self.assertFalse(w.stop_btn.isEnabled())
            error.assert_not_called()
            info.assert_not_called()

    def test_permanent_failure_ends_after_one_attempt(self):
        for exc in (PermissionError("permission"), PermanentStreamError("bad URL"), ValueError("config")):
            with patch.object(AudioWorker, "_establish_connection", side_effect=exc) as attempt:
                self.window.connect_btn.click()
                until(lambda: self.window.audio_worker is None)
                attempt.assert_called_once()
                self.assertIn(str(exc), self.window.status_label.text())
                self.assertTrue(self.window.connect_btn.isEnabled())

    def test_disable_during_retry_leaves_no_pending_retry(self):
        w = self.window
        with patch.object(AudioWorker, "_establish_connection", side_effect=StreamUnavailableError("offline")):
            w.connect_btn.click()
            until(lambda: w.audio_worker.is_reconnecting)
            w.auto_reconnect_check.setChecked(False)
            until(lambda: w.audio_worker is None)
            self.assertIn("disabled", w.status_label.text())
            self.assertTrue(w.connect_btn.isEnabled())

    def test_setup_timeout_is_not_an_offline_channel(self):
        w = self.window
        with patch.object(AudioWorker, "_load_model", side_effect=TimeoutError("download timeout")) as load, \
                patch("gui.audio_worker.wait_for_retry_delay") as retry:
            w.connect_btn.click()
            until(lambda: w.audio_worker is None)
            load.assert_called_once()
            retry.assert_not_called()
            self.assertIn("Model download failed", w.status_label.text())

    def test_save_failure_during_close_preserves_manual_export(self):
        w = self.window
        manager = Mock()
        manager.finalize_session.side_effect = PermissionError("file locked")

        def attempt(worker):
            worker.auto_save_manager = manager
            worker._connected()
            worker._publish_caption("keep this", "en", 0.9, 0.0, 1.0)
            return self.blocked_attempt()

        with patch.object(AudioWorker, "_establish_connection", attempt):
            w.connect_btn.click()
            until(self.started.is_set)
            w.close()
            self.release.set()
            until(lambda: w.audio_worker is None)
            self.assertTrue(w.isVisible())
            self.assertTrue(w.save_warning_label.isVisible())
            self.assertIn("keep this", w.transcript_data[-1]["text"])
            self.assertTrue(w.export_btn.isEnabled())
            manager.finalize_session.assert_called_once()
            with patch.object(QMessageBox, "information"):
                w.on_export_completed("manual.txt")
            self.assertFalse(w.save_warning_label.isVisible())

    def test_unsaved_captions_require_a_successful_export_or_explicit_discard(self):
        w = self.window
        w.on_transcript_ready("one line", "12:00:00", "en")
        w.on_save_warning("could not write")
        with patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Cancel):
            w.clear_transcript()
            self.assertFalse(w.close())
        with patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Save), \
                patch.object(w, "export_transcript", return_value=False):
            self.assertFalse(w.close())
            self.assertTrue(w.transcript_data)
        with patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Discard):
            w.clear_transcript()
        self.assertFalse(w.transcript_data)
        self.assertFalse(w.save_warning_label.isVisible())

    def test_stop_during_retry_finalizes_once(self):
        manager = Mock()
        worker = AudioWorker({"url": "twitch.tv/sample"})
        worker.auto_save_manager = manager
        worker._establish_connection = Mock(side_effect=StreamUnavailableError("offline"))
        worker.retry_policy.mark_connected()
        worker.start()
        try:
            until(lambda: worker.is_reconnecting)
            worker.stop_processing()
        finally:
            worker.stop_processing()
            self.assertTrue(worker.wait(2000))
        manager.finalize_session.assert_called_once()

    def test_timeout_during_retry_finalizes_once(self):
        now = [0]
        worker = AudioWorker({"url": "twitch.tv/sample"})
        worker.retry_policy = OfflineRetryPolicy(clock=lambda: now[0])
        worker.retry_policy.mark_connected()
        worker.auto_save_manager = Mock()
        worker._establish_connection = Mock(side_effect=StreamUnavailableError("offline"))
        messages = []
        worker.reconnection_failed.connect(messages.append)

        def expire(*args, **kwargs):
            now[0] += 120
            return False

        with patch("gui.audio_worker.wait_for_retry_delay", side_effect=expire):
            worker.run()
        self.assertEqual(len(messages), 1)
        self.assertIn("120", messages[0])
        worker.auto_save_manager.finalize_session.assert_called_once()


class ResourceTests(unittest.TestCase):
    def test_slow_streamlink_cleanup_is_bounded_and_idempotent(self):
        released = threading.Event()
        finished = threading.Event()
        fd, session = Mock(), Mock()
        fd.close.side_effect = lambda: released.wait(3)
        session.http.close.side_effect = finished.set
        source = StreamAudio(None, fd, session=session)
        try:
            start = time.monotonic()
            source.close(timeout=0.05)
            source.close(timeout=0.05)
            self.assertLess(time.monotonic() - start, 0.7)
        finally:
            released.set()
        self.assertTrue(finished.wait(1))
        fd.close.assert_called_once()
        session.http.close.assert_called_once()

    def test_recording_decoder_or_input_failure_is_visible(self):
        process = Mock()
        source = StreamAudio(process)
        process.wait.return_value = 0
        source.check_recording()
        process.wait.return_value = 1
        with self.assertRaisesRegex(PermanentStreamError, "incomplete"):
            source.check_recording()
        process.wait.side_effect = subprocess.TimeoutExpired("ffmpeg", 1)
        with self.assertRaisesRegex(PermanentStreamError, "did not finish"):
            source.check_recording()
        process.wait.side_effect = None
        process.wait.return_value = 0
        process.poll.return_value = None
        stream = Mock()
        stream.read.side_effect = OSError("signed-url")
        source = StreamAudio(process, stream)
        source.start_pump()
        source.close()
        with self.assertRaisesRegex(PermanentStreamError, "incomplete"):
            source.check_recording()

    def test_failed_open_releases_streamlink_session(self):
        session = Mock()
        session.streams.return_value = {}
        with patch("core.stream_source._streamlink_session", return_value=session):
            with self.assertRaises(StreamUnavailableError):
                open_stream_audio("twitch.tv/sample")
            session.http.close.assert_called_once()
            session.reset_mock()
            fd = Mock()
            session.streams.return_value = {"best": Mock()}
            session.streams.return_value["best"].open.return_value = fd
            with self.assertRaises(FileNotFoundError):
                open_stream_audio("twitch.tv/sample", popen=Mock(side_effect=FileNotFoundError()))
            session.http.close.assert_called_once()
            fd.close.assert_called_once()

    def test_terminates_before_closing_blocked_pipe(self):
        # Run the potential deadlock in a child with a hard test timeout.
        code = """
from core.process_manager import ProcessManager
import sys, subprocess, threading, time
p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(5)"], stdout=subprocess.PIPE)
t = threading.Thread(target=p.stdout.read, daemon=True)
t.start()
time.sleep(0.15)
manager = ProcessManager(timeout=1)
manager.register_process(p)
start = time.monotonic()
manager.cleanup_all()
t.join(0.2)
assert p.poll() is not None and not t.is_alive() and p.stdout.closed
assert time.monotonic() - start < 2
"""
        subprocess.run([sys.executable, "-c", code], check=True, timeout=7)

    @unittest.skipUnless(sys.platform == "win32", "FFmpeg launchers are a Windows package manager feature")
    def test_stopping_a_launcher_also_stops_the_real_ffmpeg(self):
        # Chocolatey's ffmpeg.exe starts the real one, which inherits and keeps the audio pipe.
        code = """
from core.process_manager import ProcessManager, start_with_children
import sys, subprocess, threading, time
real = "import time; print('ready', flush=True); time.sleep(20)"
launcher = f"import subprocess, sys; subprocess.run([sys.executable, '-c', {real!r}])"
p = start_with_children(subprocess.Popen, [sys.executable, "-c", launcher], stdout=subprocess.PIPE)
assert p.stdout.readline().strip() == b"ready"
t = threading.Thread(target=p.stdout.read, daemon=True)
t.start()
time.sleep(0.15)
manager = ProcessManager(timeout=2)
manager.register_process(p)
start = time.monotonic()
manager.cleanup_all()
t.join(1)
assert p.poll() is not None and not t.is_alive() and p.stdout.closed
assert time.monotonic() - start < 3
"""
        subprocess.run([sys.executable, "-c", code], check=True, timeout=15)

    def test_grace_period_precedes_kill(self):
        for stubborn in (True, False):
            order = []
            proc = Mock(stdin=None, stdout=None, stderr=None)
            proc.poll.side_effect = lambda: 0 if "reaped" in order else None
            proc.terminate.side_effect = lambda: order.append("terminate")
            proc.kill.side_effect = lambda: order.append("kill")

            def wait(timeout):
                self.assertGreater(timeout, 0)
                order.append("wait")
                if stubborn and "kill" not in order:
                    raise subprocess.TimeoutExpired("child", timeout)
                order.append("reaped")

            proc.wait.side_effect = wait
            manager = ProcessManager(timeout=1)
            manager.register_process(proc)
            manager.cleanup_all()
            self.assertEqual(order[:2], ["terminate", "wait"])
            self.assertEqual("kill" in order, stubborn)
            self.assertEqual(manager.processes, [])

    def test_finite_input_preserves_all_samples_and_cancels(self):
        self.assertTrue(is_recording("https://www.twitch.tv/videos/42"))
        self.assertTrue(is_recording("https://clips.twitch.tv/Example"))
        self.assertTrue(is_recording("C:/example.wav", True))
        self.assertFalse(is_recording("https://www.twitch.tv/channel"))
        self.assertFalse(is_recording("https://example.test/live.m3u8", True))
        samples = 600 * SAMPLE_RATE + 4321
        reader = PcmReader(io.BytesIO(bytes(samples * 2)), recording=True)
        received = 0
        while True:
            chunk = reader.read_chunk(5 * SAMPLE_RATE, 15 * SAMPLE_RATE, 30 * SAMPLE_RATE)
            if chunk is None:
                break
            self.assertEqual(chunk.start, received)
            self.assertEqual(chunk.dropped, 0)
            self.assertLessEqual(chunk.backlog, 30 * SAMPLE_RATE)
            received = chunk.end
        self.assertEqual(received, samples)
        reader = PcmReader(io.BytesIO(bytes(80 * SAMPLE_RATE)), recording=True)
        self.assertTrue(reader.wait_for_audio())
        self.assertIsNone(reader.read_chunk(1, 1, should_stop=lambda: True))
        reader.close()
        reader._thread.join(1)
        self.assertFalse(reader._thread.is_alive())


if __name__ == "__main__":
    unittest.main()
