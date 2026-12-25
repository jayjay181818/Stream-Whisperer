#!/usr/bin/env python3
"""Focused runtime smoke tests for backend selection, rendering, and exports."""

import os
import sys
import tempfile

from gui_test_support import temporary_settings
from PySide6.QtWidgets import QApplication

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def test_model_config_large_v3():
    from core.config import ModelConfig

    ModelConfig(name="large-v3")


def test_cli_faster_whisper_config():
    import translator

    config = translator.build_faster_whisper_args("large-v3", device="auto")
    assert config["model_id"] == "large-v3"
    assert config["device"] == "auto"
    assert "model_path" not in config


def test_html_escaping(app):
    from gui.main_window import MainWindow

    window = MainWindow(settings=temporary_settings())
    window.non_english_color_combo.setCurrentText("green")
    rendered = window.get_colored_text("<b>alert</b>", "es")
    window.close()
    assert "&lt;b&gt;alert&lt;/b&gt;" in rendered
    assert "<b>alert</b>" not in rendered


def test_srt_timestamps():
    from gui.export_manager import ExportManager

    manager = ExportManager()
    entries = [
        {"timestamp": "00:12:34", "language": "en", "text": "First"},
        {"timestamp": "00:12:40", "language": "en", "text": "Second"},
    ]
    with tempfile.NamedTemporaryFile(delete=False, suffix=".srt") as handle:
        path = handle.name
    try:
        manager._export_srt(entries, path)
        with open(path, "r", encoding="utf-8") as handle:
            content = handle.read()
        assert "00:12:34,000 --> 00:12:40,000" in content
        assert "00:00:12:34" not in content
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def test_greedy_beam_for_faster_whisper():
    from core.utils import faster_whisper_decode_options

    # Beam 0 in the UI/CLI becomes beam_size=None, which faster-whisper rejects
    assert faster_whisper_decode_options({"beam_size": None, "task": "translate"}) == {
        "beam_size": 1, "task": "translate"}
    assert faster_whisper_decode_options({})["beam_size"] == 1
    assert faster_whisper_decode_options({"beam_size": 5})["beam_size"] == 5


def test_worker_stop_before_start():
    from gui.audio_worker import AudioWorker

    worker = AudioWorker({"url": "twitch.tv/example", "save_transcripts": False})
    worker.stop_processing()
    assert worker.should_stop


def test_dual_processing_follows_display_mode(app):
    from types import SimpleNamespace
    from gui.main_window import MainWindow

    window = MainWindow(settings=temporary_settings())
    try:
        window.dual_processing_check.setChecked(True)
        window.language_display_combo.setCurrentText("Translated Only")
        assert not window._dual_processing_needed()
        window.language_display_combo.setCurrentText("Both Languages")
        assert window._dual_processing_needed()

        # A running session picks up display-mode changes immediately
        window.audio_worker = SimpleNamespace(enable_dual_processing=True)
        window.language_display_combo.setCurrentText("Translated Only")
        assert window.audio_worker.enable_dual_processing is False
        window.language_display_combo.setCurrentText("Original Only")
        assert window.audio_worker.enable_dual_processing is True
        window.dual_processing_check.setChecked(False)
        assert window.audio_worker.enable_dual_processing is False
    finally:
        window.audio_worker = None
        window.close()


def test_transcript_filters(app):
    from gui.main_window import MainWindow

    window = MainWindow(settings=temporary_settings())
    try:
        # The overlay window is only built when first detached
        assert window._detached_window is None

        def lines():
            text = window.transcript_display.toPlainText().strip()
            return text.splitlines() if text else []

        window.clear_transcript()
        window.language_filter_combo.setCurrentText("Non-English Only")
        window.on_transcript_ready("hola amigos", "12:00:00", "es", "", "", 0.95)
        window.on_transcript_ready("hello friends", "12:00:05", "en", "", "", 0.95)
        assert lines() == ["[12:00:00] hola amigos"], lines()  # shown once, English filtered

        window.language_filter_combo.setCurrentText("All Languages")
        window.contains_filter_input.setText("friends")
        assert lines() == ["[12:00:05] hello friends"], lines()
        window.contains_filter_input.clear()

        window.on_transcript_ready("mumble", "12:00:10", "en", "", "", 0.4)
        window.on_transcript_ready("no score", "12:00:15", "en", "", "", -1.0)
        window.confidence_filter_combo.setCurrentText("Medium (>70%)")
        assert "[12:00:10] mumble" not in lines() and "[12:00:15] no score" in lines(), lines()
        window.confidence_filter_combo.setCurrentText("All")
        assert len(lines()) == 4, lines()
    finally:
        window.close()


def test_pcm_reader_catch_up_policy():
    import io
    import numpy as np
    from core.audio_reader import PcmReader, SAMPLE_RATE

    def reader_for(seconds):
        samples = (np.arange(int(seconds * SAMPLE_RATE)) % 30000).astype(np.int16)
        reader = PcmReader(io.BytesIO(samples.tobytes()))
        reader._thread.join(5)  # consume the whole "stream"
        return reader

    sec = SAMPLE_RATE
    # Behind by 12 s with a 5 s interval: merge up to 10 s, then the 2 s tail, then end
    reader = reader_for(12)
    first = reader.read_chunk(5 * sec, 10 * sec)
    assert (first.start, first.end, first.backlog, first.dropped) == (0, 10 * sec, 2 * sec, 0)
    assert first.audio[1] * 32768 == 1  # samples in order, scaled to [-1, 1]
    tail = reader.read_chunk(5 * sec, 10 * sec)
    assert (tail.start, tail.end) == (10 * sec, 12 * sec)
    assert reader.read_chunk(5 * sec, 10 * sec) is None

    # More than the allowed backlog: skip to the newest interval
    reader = reader_for(40)
    chunk = reader.read_chunk(5 * sec, 15 * sec, max_backlog_samples=30 * sec)
    assert chunk.dropped == 35 * sec and (chunk.start, chunk.end) == (35 * sec, 40 * sec)


def test_language_lock():
    from gui.audio_worker import AudioWorker

    worker = AudioWorker({"url": "twitch.tv/example", "save_transcripts": False, "lock_language": True})
    worker.language_lock.update("de", "hallo")
    worker.language_lock.update("en", "hello")   # disagreement restarts the count
    worker.language_lock.update("de", "")        # silent chunks don't count
    worker.language_lock.update("de", "ja")
    worker.language_lock.update("de", "genau")
    assert worker.language_lock.language is None
    worker.language_lock.update("de", "gut")
    assert worker.language_lock.language == "de"


def test_streaming_local_agreement():
    from types import SimpleNamespace
    import numpy as np
    from core.streaming import StreamingTranscriber, SAMPLE_RATE

    class ScriptedModel:
        """Returns one scripted pass per transcribe() call: [(start, end, word), ...]"""
        def __init__(self, passes):
            self.passes = list(passes)

        def transcribe(self, audio, **kwargs):
            words = [SimpleNamespace(start=s, end=e, word=w) for s, e, w in self.passes.pop(0)]
            segment = SimpleNamespace(start=0.0, end=words[-1].end if words else 0.0,
                                      avg_logprob=-0.1, words=words)
            return iter([segment]), SimpleNamespace(language="en")

    model = ScriptedModel([
        [(0.0, 0.4, " hello"), (0.5, 0.9, " world")],
        [(0.0, 0.4, " hello"), (0.5, 0.9, " world"), (1.0, 1.3, " how")],
        # boundaries jitter between passes; "world" must not be committed twice
        [(0.05, 0.45, " hello"), (0.45, 0.85, " world"), (1.0, 1.3, " how"), (1.4, 1.8, " are")],
    ])
    streamer = StreamingTranscriber(model)
    streamer.insert_audio(np.zeros(SAMPLE_RATE, np.float32))
    assert streamer.process() == []                      # nothing confirmed after one pass
    assert [w.text for w in streamer.process()] == [" hello", " world"]
    assert [w.text for w in streamer.process()] == [" how"]
    assert [w.text for w in streamer.flush()] == [" are"]  # a pause commits what is pending
    assert streamer.buffered_seconds == 0 and streamer.offset == 1.0

    # A word cut off by the end of the buffer ("of-") is only confirmed once it continues
    model = ScriptedModel([
        [(0.0, 0.3, " kind"), (0.3, 0.5, " of-")],
        [(0.0, 0.3, " kind"), (0.3, 0.5, " of-")],
        [(0.0, 0.3, " kind"), (0.3, 0.5, " of"), (0.6, 1.0, " warm")],
        [(0.0, 0.3, " kind"), (0.3, 0.5, " of"), (0.6, 1.0, " warm-")],
    ])
    streamer = StreamingTranscriber(model)
    streamer.insert_audio(np.zeros(SAMPLE_RATE, np.float32))
    streamer.process()
    assert [w.text for w in streamer.process()] == [" kind"]
    assert [w.text for w in streamer.process()] == [" of"]
    streamer.process()
    assert [w.text for w in streamer.flush()] == [" warm"]  # hyphen dropped at a pause


def test_force_reconnect(app):
    import time
    from gui.audio_worker import AudioWorker
    from gui.main_window import MainWindow

    # The worker only records the request; the reconnect runs on its own thread
    worker = AudioWorker({"url": "twitch.tv/example", "save_transcripts": False})
    stopped = []
    worker._request_process_stop = lambda: stopped.append(True)
    start = time.perf_counter()
    worker.force_reconnect()
    assert time.perf_counter() - start < 0.1
    assert worker._reconnect_requested and stopped

    # After auto-reconnection gave up (no running worker), the button starts a new session
    window = MainWindow(settings=temporary_settings())
    try:
        started = []
        window.start_transcription = lambda: started.append(True)
        window.force_reconnect()
        assert started
    finally:
        window.close()


def main():
    app = QApplication.instance() or QApplication(sys.argv)
    tests = [
        test_model_config_large_v3,
        test_cli_faster_whisper_config,
        lambda: test_html_escaping(app),
        test_srt_timestamps,
        test_greedy_beam_for_faster_whisper,
        test_worker_stop_before_start,
        lambda: test_dual_processing_follows_display_mode(app),
        lambda: test_transcript_filters(app),
        test_pcm_reader_catch_up_policy,
        test_language_lock,
        test_streaming_local_agreement,
        lambda: test_force_reconnect(app),
    ]

    failures = 0
    for test in tests:
        try:
            test()
            print(f"PASS: {getattr(test, '__name__', 'html_escaping')}")
        except Exception as e:
            failures += 1
            print(f"FAIL: {getattr(test, '__name__', 'html_escaping')}: {e}")

    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
