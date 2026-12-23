"""Offline CLI lifecycle tests. No model, stream, user settings or GPU required."""

import io
import signal
import sys
import unittest
from contextlib import redirect_stderr
from types import SimpleNamespace
from unittest.mock import Mock, patch

import translator
from core.retry_policy import OfflineRetryPolicy, PermanentStreamError, StreamUnavailableError


class CliSessions(unittest.TestCase):
    def setUp(self):
        self.before = signal.getsignal(signal.SIGINT)
        self.model = SimpleNamespace(supported_languages=["en", "ja"])
        self.saved = Mock()
        self.process = Mock()
        self.start_patch(patch("translator.setup_logging"))
        self.start_patch(patch("translator.get_logger"))
        self.which = self.start_patch(patch("translator.shutil.which", return_value="ffmpeg"))
        self.start_patch(patch("translator.ProcessManager", return_value=self.process))
        self.start_patch(patch("translator.create_auto_save_manager", return_value=self.saved))
        self.load = self.start_patch(patch("translator.setup_models", return_value=(self.model, None)))
        self.open = self.start_patch(patch("translator.open_stream"))
        self.wait = self.start_patch(patch("translator.wait_for_retry_delay", return_value=False))

    def start_patch(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    def tearDown(self):
        self.assertIs(signal.getsignal(signal.SIGINT), self.before)

    @staticmethod
    def interrupt(*args, **kwargs):
        signal.getsignal(signal.SIGINT)(signal.SIGINT, None)

    def session(self, url="twitch.tv/example", **kwargs):
        return translator.main(url, faster_whisper_args={"model_id": "tiny"}, use_vad=False,
                               save_transcripts=True, interval=1, **kwargs)

    def test_interrupt_during_processing_cleans_up_and_saves_once(self):
        source = Mock()
        self.open.return_value = (object(), source)

        def decode(*args, **kwargs):
            kwargs["on_audio"]()
            self.saved.add_transcript_entry("Hello", "11:22:33")
            self.interrupt()

        with patch("translator.handle_audio_stream", side_effect=decode):
            self.assertEqual(self.session(), 0)
        source.close.assert_called_once()
        self.process.cleanup_all.assert_called_once()
        self.saved.add_transcript_entry.assert_called_once()
        self.saved.finalize_session.assert_called_once()
        self.wait.assert_not_called()

    def test_interrupt_during_cleanup_or_final_save_preserves_pending_output(self):
        for stage in ("cleanup", "save"):
            with self.subTest(stage=stage):
                source = Mock()
                self.open.return_value = (object(), source)
                self.saved.reset_mock(side_effect=True)
                self.process.reset_mock(side_effect=True)
                if stage == "cleanup":
                    self.process.cleanup_all.side_effect = self.interrupt
                else:
                    self.saved.finalize_session.side_effect = self.interrupt
                with patch("translator.handle_audio_stream", return_value=True):
                    self.assertEqual(self.session(auto_reconnect=False), 0)
                source.close.assert_called_once()
                self.process.cleanup_all.assert_called_once()
                self.saved.finalize_session.assert_called_once()

    def test_interrupt_during_retry(self):
        self.open.side_effect = StreamUnavailableError("Offline")
        self.wait.side_effect = self.interrupt
        self.assertEqual(self.session(), 0)
        self.open.assert_called_once()
        self.saved.finalize_session.assert_called_once()

    def test_empty_retries_do_not_extend_deadline(self):
        now = [0]
        policy = OfflineRetryPolicy(clock=lambda: now[0])
        self.open.side_effect = lambda *args: (SimpleNamespace(stdout=io.BytesIO(
            b"\0" * 32 if self.open.call_count == 1 else b"")), Mock())

        def tick(delay, *args, **kwargs):
            now[0] += delay
            self.assertLessEqual(now[0], 120)
            return not kwargs["should_stop"]()

        self.wait.side_effect = tick
        with patch("translator.OfflineRetryPolicy", return_value=policy):
            self.assertEqual(self.session(), 0)
        self.assertEqual(self.wait.call_count, 12)
        self.assertTrue(policy.should_stop_after_timeout())
        self.load.assert_called_once()
        self.saved.finalize_session.assert_called_once()

    def test_reconnect_reuses_model_and_preserves_caption_timeline(self):
        sources = [Mock(), Mock()]
        self.open.side_effect = [(SimpleNamespace(stdout=io.BytesIO(b"\0" * 32000)), s) for s in sources]
        self.wait.side_effect = [True, False]
        segment = SimpleNamespace(text="駅", start=0, end=1, avg_logprob=-0.2)
        self.model.transcribe = Mock(return_value=([segment], SimpleNamespace(language="ja")))
        with patch("translator.TranscriptLogger"):
            self.assertEqual(self.session(task="transcribe"), 0)
        self.load.assert_called_once()
        for source in sources:
            source.close.assert_called_once()
        calls = self.saved.add_transcript_entry.call_args_list
        self.assertEqual([(c.kwargs["start_seconds"], c.kwargs["end_seconds"]) for c in calls], [(0, 1), (1, 2)])
        self.assertEqual(calls[0].kwargs["original_text"], "駅")
        self.assertEqual(calls[0].args[2], "ja")
        self.assertGreater(calls[0].args[3], 0)
        self.saved.finalize_session.assert_called_once()

    def test_bad_input_and_missing_executable_stop_before_model_load(self):
        self.which.return_value = None
        self.assertEqual(self.session(), 1)
        self.which.return_value = "ffmpeg"
        for interval in (0, 31):
            self.assertEqual(translator.main("channel", interval=interval), 1)
        self.load.assert_not_called()
        self.open.assert_not_called()
        self.wait.assert_not_called()

    def test_model_download_error_is_permanent(self):
        self.load.side_effect = ConnectionError("Failed to download the model")
        self.assertEqual(self.session(), 1)
        self.open.assert_not_called()
        self.wait.assert_not_called()
        self.saved.finalize_session.assert_called_once()

    def test_permanent_error_disabled_retry_or_recording_stops_once(self):
        for error, options in (
            (PermanentStreamError("unsupported"), {}),
            (StreamUnavailableError("offline"), {"auto_reconnect": False}),
            (TimeoutError("offline"), {"url": "twitch.tv/videos/12"}),
        ):
            with self.subTest(error=error):
                self.open.side_effect = error
                self.assertEqual(self.session(**options), 1)
                self.open.assert_called_once()
                self.open.reset_mock()
                self.wait.assert_not_called()

    def test_empty_file_and_failed_final_save_report_failure(self):
        self.open.return_value = (SimpleNamespace(stdout=io.BytesIO()), Mock())
        self.assertEqual(self.session("file.wav", direct_url=True), 1)
        self.saved.finalize_session.side_effect = OSError("Disk full")
        with patch("translator.handle_audio_stream", return_value=True):
            self.assertEqual(self.session("file.wav", direct_url=True), 1)
        self.wait.assert_not_called()

    def test_parser_validates_options_and_language(self):
        def parse(*args):
            with patch.object(sys, "argv", ["translator.py", "sample", "--use_faster_whisper", *args]), \
                    patch.object(sys, "stdout", io.StringIO()), redirect_stderr(io.StringIO()):
                return translator.cli()

        with patch("translator.main", return_value=0) as main:
            for args in [("--interval", "0"), ("--interval", "31"), ("--history_buffer_size", "-1"),
                         ("--language", "nonsense"), ("--model", "small.en", "--language", "fr"),
                         ("--beam_size", "-1"), ("--best_of", "0")]:
                with self.subTest(args=args), self.assertRaises(SystemExit) as exc:
                    parse(*args)
                self.assertEqual(exc.exception.code, 2)
            main.assert_not_called()
            self.assertEqual(parse("--language", "English", "--log_level", "ERROR"), 0)
            self.assertEqual(main.call_args.kwargs["language"], "en")
            self.assertEqual(main.call_args.kwargs["log_level"], "ERROR")


if __name__ == "__main__":
    unittest.main()
