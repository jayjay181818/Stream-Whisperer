"""Check failed chunks, repeated speech and missing voice detection in both apps. No model or GPU required."""

import io
import signal
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import gui_test_support  # noqa: F401  (selects the offscreen platform before Qt loads)
import numpy as np

import translator
from core.audio_reader import SAMPLE_RATE
from core.captions import LanguageLock, RingBuffer
from gui.audio_worker import AudioWorker

INFO = SimpleNamespace(language="en")
SECOND = b"\1\0" * SAMPLE_RATE


def seg(text, start, end, **extra):
    return SimpleNamespace(text=text, start=start, end=end, avg_logprob=-0.2, **extra)


def spoken(*texts, seconds=0.6, **extra):
    """Segments that follow each other, each with its own time in the audio."""
    return [seg(text, i * seconds, (i + 1) * seconds, **extra) for i, text in enumerate(texts)]


def run_cli(transcribe, chunks=1, url="twitch.tv/example", backend="faster", vad=None, **options):
    """Run a whole CLI session on fake audio. Returns (exit code, captions, log messages, model)."""
    model = SimpleNamespace(supported_languages=["en"], transcribe=Mock(side_effect=transcribe))
    process = SimpleNamespace(stdout=io.BytesIO(SECOND * chunks))
    logger, captions = Mock(), []
    writer = SimpleNamespace(log_transcript=lambda time, language, text: captions.append(text))
    # One chunk per interval, however fast the fake audio arrives
    read = translator.PcmReader.read_chunk
    with patch("translator.setup_logging"), patch("translator.get_logger", return_value=logger), \
            patch("translator.shutil.which", return_value="ffmpeg"), \
            patch("translator.is_openai_whisper_available", return_value=True), \
            patch("translator.ProcessManager"), patch("translator.TranscriptLogger", return_value=writer), \
            patch("translator.setup_models", return_value=(model, vad)), \
            patch("translator.open_stream", return_value=(process, Mock())), \
            patch("translator.wait_for_retry_delay", return_value=False), \
            patch.object(translator.PcmReader, "read_chunk",
                         lambda self, low, high, backlog=None, **kw: read(self, low, low, None, **kw)):
        code = translator.main(url, interval=1, task="transcribe",
                               faster_whisper_args={"model_id": "tiny"} if backend == "faster" else None, **options)
    log = [str(c.args[0]) % c.args[1:] for name in ("info", "warning", "error")
           for c in getattr(logger, name).call_args_list]
    return code, captions, log, model


def gui_worker(data=SECOND, **options):
    config = dict(url="twitch.tv/sample", faster_whisper_args={"model_id": "tiny"}, interval=1, use_vad=False,
                  task="transcribe", max_merged_intervals=1, auto_reconnect_enabled=False)
    config.update(options)
    worker = AudioWorker(config)
    worker.process_manager = Mock()  # the fake process has nothing to clean up
    worker.open_stream_with_proxy = Mock(return_value=(SimpleNamespace(stdout=io.BytesIO(data)), None))
    return worker


def gui_caption(segments, **options):
    worker = gui_worker(**options)
    worker.model = Mock()
    worker.model.transcribe.side_effect = lambda *args, **kwargs: (iter(segments), INFO)
    captions = []
    worker.transcript_ready.connect(lambda *args: captions.append(args))
    assert worker._establish_connection()
    worker._process_audio_stream()
    return captions[0]


class FailedChunks(unittest.TestCase):
    def test_cli_skips_a_failed_chunk_and_continues(self):
        calls = iter([1, RuntimeError("bad chunk"), 3, 4])

        def transcribe(*args, **kwargs):
            step = next(calls)
            if isinstance(step, Exception):
                raise step
            return iter([seg(f" Line {step}.", 0, 1)]), INFO

        code, captions, log, model = run_cli(transcribe, chunks=4)
        self.assertEqual(captions, [" Line 1.", " Line 3.", " Line 4."])
        self.assertEqual(code, 0)
        self.assertEqual(model.transcribe.call_count, 4)
        self.assertEqual(sum("bad chunk" in line for line in log), 1)

    def test_cli_survives_an_error_while_segments_are_being_decoded(self):
        def broken():
            yield seg(" Half", 0, 0.5)
            raise RuntimeError("decode failed")

        results = iter([broken(), iter([seg(" Whole.", 0, 1)])])
        code, captions, _, _ = run_cli(lambda *a, **k: (next(results), INFO), chunks=2)
        self.assertEqual((code, captions), (0, [" Whole."]))

    def test_cli_stops_when_errors_keep_happening(self):
        code, captions, log, model = run_cli(RuntimeError("CUDA out of memory"), chunks=12)
        self.assertEqual(code, 1)
        self.assertEqual(captions, [])
        self.assertEqual(model.transcribe.call_count, 5)
        self.assertTrue(any("failed 5 times in a row: CUDA out of memory" in line for line in log), log)

    def test_cli_error_count_starts_again_after_a_success(self):
        count = iter(range(12))

        def transcribe(*args, **kwargs):
            if next(count) % 4 != 3:
                raise RuntimeError("now and then")
            return iter([seg(" Fine.", 0, 1)]), INFO

        code, captions, _, model = run_cli(transcribe, chunks=12)
        self.assertEqual((code, len(captions), model.transcribe.call_count), (0, 3, 12))

    def test_silence_between_failures_does_not_hide_a_broken_model(self):
        silent = iter([False, True] * 10)
        vad = SimpleNamespace(no_speech=lambda audio: next(silent))
        code, _, _, model = run_cli(RuntimeError("broken"), chunks=20, vad=vad)
        self.assertEqual((code, model.transcribe.call_count), (1, 5))
        silent = iter([False, True] * 10)
        worker = gui_worker(SECOND * 20)
        worker.model = Mock()
        worker.model.transcribe.side_effect = RuntimeError("broken")
        assert worker._establish_connection()
        worker.processing_config["use_vad"], worker.vad = True, vad
        with self.assertRaisesRegex(RuntimeError, "failed 5 times in a row"):
            worker._process_audio_stream()

    def test_language_lock_survives_a_reconnect_in_both_apps(self):
        asked = []

        def transcribe(audio, language=None, **kwargs):
            asked.append(language)
            return iter([seg(f" {len(asked)}", 0, 1)]), SimpleNamespace(language="ja")

        model = SimpleNamespace(transcribe=transcribe)
        process = lambda: SimpleNamespace(stdout=io.BytesIO(SECOND * 4))
        config = {"interval": 1, "history_buffer_size": 0, "language": None, "decode_options": {},
                  "language_lock": LanguageLock(True)}
        limit = patch("core.captions.MAX_CHUNK_SECONDS", 1)  # one interval per call
        with limit, patch("translator.TranscriptLogger"):
            for _ in range(2):
                translator.handle_audio_stream(process(), model, None, config, {"model_id": "tiny"})
        self.assertEqual(asked, [None] * 3 + ["ja"] * 5)

        asked.clear()
        worker = gui_worker(lock_language=True)
        worker.model = model
        for _ in range(2):
            worker.open_stream_with_proxy.return_value = (process(), None)
            assert worker._establish_connection()
            worker._process_audio_stream()
        self.assertEqual(asked, [None] * 3 + ["ja"] * 5)

    def test_failed_audio_is_not_sent_again_as_context(self):
        lengths = []

        def transcribe(audio, **kwargs):
            lengths.append(len(audio) // SAMPLE_RATE)
            if len(lengths) == 2:
                raise RuntimeError("bad audio")
            part = {"start": 0, "end": 1, "text": f" {len(lengths)}", "temperature": 0, "no_speech_prob": 0,
                    "avg_logprob": -0.2}
            return {"text": part["text"], "segments": [part], "language": "en"}

        code, _, _, _ = run_cli(transcribe, chunks=4, backend="openai", history_buffer_size=3)
        self.assertEqual((code, lengths), (0, [1, 2, 1, 2]))
        lengths.clear()
        worker = gui_worker(SECOND * 4, faster_whisper_args=None, history_buffer_size=3)
        worker.model = Mock()
        worker.model.transcribe.side_effect = transcribe
        assert worker._establish_connection()
        worker._process_audio_stream()
        self.assertEqual(lengths, [1, 2, 1, 2])

    def test_recording_stops_on_the_first_error_in_both_apps(self):
        code, _, log, model = run_cli(RuntimeError("bad chunk"), chunks=3, url="file.wav", direct_url=True)
        self.assertEqual((code, model.transcribe.call_count), (1, 1))
        self.assertTrue(any("Recording transcription interrupted: bad chunk" in line for line in log), log)
        worker = gui_worker(SECOND * 3, url="file.wav", direct_url=True)
        worker.model = Mock()
        worker.model.transcribe.side_effect = RuntimeError("bad chunk")
        errors = []
        worker.error_occurred.connect(errors.append)
        with patch("gui.audio_worker.shutil.which", return_value="ffmpeg"):
            worker.run()
        self.assertEqual(errors, ["Recording transcription interrupted: bad chunk"])

    def test_ctrl_c_during_transcription_exits_at_once(self):
        self.assertIs(threading.current_thread(), threading.main_thread())

        def press(*args, **kwargs):
            signal.getsignal(signal.SIGINT)(signal.SIGINT, None)

        def press_inside_a_library_that_replaces_the_exception(*args, **kwargs):
            try:
                press()
            except KeyboardInterrupt:
                raise SystemError("interrupted") from None

        for action in (press, press_inside_a_library_that_replaces_the_exception):
            with self.subTest(action=action.__name__):
                code, captions, _, model = run_cli(action, chunks=5)
                self.assertEqual((code, captions, model.transcribe.call_count), (0, [], 1))


class RepeatedSpeech(unittest.TestCase):
    CASES = {
        # Real speech: every copy has its own time in the audio
        "short words": (spoken(" No.", " No.", " No.", " Stop."), " No. No. No. Stop."),
        "chant": (spoken(*[" USA!"] * 7), " USA!" * 7),
        "sentence said twice": (spoken(" I told you to leave.", " I told you to leave.", seconds=1.5),
                                " I told you to leave." * 2),
        "japanese": (spoken("やめて", "やめて", "逃げろ", seconds=0.8), "やめてやめて逃げろ"),
        # Loops and copies of the same audio
        "sentence loop": (spoken(*[" Thanks for watching this video!"] * 8, seconds=2),
                          " Thanks for watching this video!"),
        "japanese loop": (spoken(*["ご視聴ありがとうございました"] * 5, seconds=2), "ご視聴ありがとうございました"),
        "endless short word": (spoken(*[" Okay."] * 30), " Okay."),
        "compressed loop": (spoken(*[" Please subscribe to my channel."] * 3, seconds=2, compression_ratio=2.9),
                            " Please subscribe to my channel."),
        "loop, then speech": (spoken(*[" Thanks for watching this video!"] * 5, " Hello.", seconds=2),
                              " Thanks for watching this video! Hello."),
        "same audio twice": ([seg(" Hello there.", 0, 2), seg(" Hello there.", 0.2, 2.1), seg(" Bye.", 2.1, 3)],
                             " Hello there. Bye."),
        "no time to be spoken": ([seg(" Thank you.", 0, 1), seg(" Thank you.", 1, 1), seg(" Thank you.", 1, 1.1)],
                                 " Thank you."),
        "decoded from silence": (spoken(" Thank you.", " Thank you.", no_speech_prob=0.9), " Thank you."),
    }

    def test_cli(self):
        for name, (segments, expected) in self.CASES.items():
            with self.subTest(name):
                code, captions, _, _ = run_cli(lambda *a, **k: (iter(segments), INFO))
                self.assertEqual((code, captions), (0, [expected]))

    def test_gui(self):
        for name, (segments, expected) in self.CASES.items():
            with self.subTest(name):
                self.assertEqual(gui_caption(segments)[0], expected)

    def test_gui_original_text_in_dual_mode(self):
        worker = gui_worker()
        worker.model = Mock()
        assert worker._establish_connection()
        for name, (segments, expected) in self.CASES.items():
            with self.subTest(name):
                worker.model.transcribe.return_value = (iter(segments), INFO)
                text = worker._get_original_text(np.zeros(10), "ja", {"model_id": "tiny"}, {"task": "translate"})
                self.assertEqual(text, expected.strip())

    def test_context_still_resets_when_chunks_loop(self):
        """has_repetition() compares whole chunks, so it needs one form for a loop of any length."""
        from core.repetition import drop_false_repeats
        history = RingBuffer(3)
        for copies in (6, 9):
            loop = spoken(*[" Thanks for watching this video!"] * copies, seconds=2)
            history.append("".join(s.text for s in drop_false_repeats(loop)))
        self.assertTrue(history.has_repetition())
        history.clear()
        for texts in ([" No.", " No."], [" No."]):  # used to look the same once the repeats were dropped
            history.append("".join(s.text for s in drop_false_repeats(spoken(*texts))))
        self.assertFalse(history.has_repetition())


class MissingVoiceDetection(unittest.TestCase):
    def setUp(self):
        patcher = patch("faster_whisper.vad.get_vad_model", side_effect=RuntimeError("silero file is missing"))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_cli_says_so_once_and_continues(self):
        logger = Mock()
        with patch("translator.get_logger", return_value=logger), \
                patch("translator.load_faster_whisper_model", return_value=("model", "cpu")):
            model, vad = translator.setup_models("tiny", {"model_id": "tiny"}, use_vad=True)
        self.assertEqual(model, "model")
        self.assertFalse(vad and vad.no_speech(np.zeros(SAMPLE_RATE, np.float32)))
        warnings = [c.args[0] for c in logger.warning.call_args_list]
        self.assertEqual(len(warnings), 1, warnings)
        self.assertIn("Voice detection could not be loaded", warnings[0])
        self.assertIn("silero file is missing", warnings[0])
        self.assertFalse([c for c in logger.info.call_args_list if "enabled" in c.args[0]])

    def test_gui_says_so_once_and_continues(self):
        worker = gui_worker(use_vad=True)
        model = Mock()
        model.transcribe.side_effect = lambda *args, **kwargs: (iter([seg(" Hello.", 0, 1)]), INFO)
        status, debug, captions = [], [], []
        worker.stream_status_changed.connect(status.append)
        worker.debug_log.connect(debug.append)
        worker.transcript_ready.connect(lambda *args: captions.append(args[0]))
        with patch("gui.audio_worker.load_faster_whisper_model", return_value=(model, "cpu")):
            for _ in range(2):  # the second pass is a reconnect
                worker.open_stream_with_proxy.return_value = (SimpleNamespace(stdout=io.BytesIO(SECOND)), None)
                assert worker._establish_connection()
                worker._process_audio_stream()
                worker.cleanup()
        self.assertEqual(captions, [" Hello.", " Hello."])
        for messages in (status, debug):
            found = [m for m in messages if "Voice detection could not be loaded" in m]
            self.assertEqual(len(found), 1, messages)
        # It has to be the status that stays up while captions arrive, not one replaced while connecting
        self.assertIn("Voice detection", status[status.index("Waiting for audio...") + 1])

    def test_no_warning_when_it_loads_or_is_switched_off(self):
        worker = gui_worker(use_vad=False)
        status = []
        worker.stream_status_changed.connect(status.append)
        with patch("gui.audio_worker.load_faster_whisper_model", return_value=(Mock(), "cpu")):
            assert worker._establish_connection()
            worker._connected()
        self.assertIn("Connected - Processing audio...", status)
        self.assertFalse([m for m in status if "Voice detection" in m])


if __name__ == "__main__":
    unittest.main()
