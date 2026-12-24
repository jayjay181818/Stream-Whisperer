"""Check pause cutting: exact reconstruction, limits, timing, tails, silence, noise and settings."""

import io
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import wave

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PySide6.QtWidgets import QApplication

from core.audio_reader import PcmReader, SAMPLE_RATE
from core.segmenter import PauseSegmenter
from gui.audio_worker import AudioWorker
from gui.main_window import MainWindow
from gui_test_support import temporary_settings
import translator

RNG = np.random.default_rng(7)


def seconds(value):
    return int(value * SAMPLE_RATE)


def speech(*pattern, level=0.2, floor=0.0005):
    """int16 test signal from (seconds, is_speech) pairs: noise bursts with a syllable rhythm."""
    parts = []
    for length, talking in pattern:
        count = seconds(length)
        noise = RNG.normal(0, 1, count)
        if talking:
            rhythm = 0.6 + 0.4 * np.sin(2 * np.pi * 4 * np.arange(count) / SAMPLE_RATE)
            parts.append(noise * level * rhythm)
        else:
            parts.append(noise * floor)
    return (np.clip(np.concatenate(parts), -1, 1) * 32767).astype(np.int16)


def talk(total):
    """Speech phrases of random length separated by random pauses."""
    pattern, length = [], 0
    while length < total:
        pattern += [(RNG.uniform(0.4, 4), True), (RNG.uniform(0.05, 0.9), False)]
        length += pattern[-1][0] + pattern[-2][0]
    return speech(*pattern)[:seconds(total)]


class LivePipe:
    """A pipe that delivers audio when told to, like a live stream."""

    def __init__(self):
        self.data, self.closed, self.cond = bytearray(), False, threading.Condition()

    def feed(self, samples):
        with self.cond:
            self.data += samples.tobytes()
            self.cond.notify_all()

    def end(self):
        with self.cond:
            self.closed = True
            self.cond.notify_all()

    def read(self, size):
        with self.cond:
            self.cond.wait_for(lambda: self.data or self.closed)
            block = bytes(self.data[:size])
            del self.data[:size]
            return block


def wait_buffered(reader, samples):
    deadline = time.monotonic() + 5
    while reader.buffered_seconds * SAMPLE_RATE < samples:
        assert time.monotonic() < deadline, "reader did not buffer the audio"
        time.sleep(0.005)


class SegmenterTests(unittest.TestCase):
    def check_split(self, audio, interval):
        segmenter = PauseSegmenter(interval)
        chunks = list(segmenter.split(audio))
        position = 0
        for chunk in chunks:
            self.assertEqual(chunk.start, position)
            self.assertEqual(chunk.end - chunk.start, len(chunk.audio))
            position = chunk.end
        self.assertEqual(position, len(audio))
        if len(audio):
            np.testing.assert_array_equal(np.concatenate([c.audio for c in chunks]), audio)
        for chunk in chunks[:-1]:
            self.assertGreaterEqual(len(chunk.audio), segmenter.min_samples)
        for chunk in chunks:
            self.assertLessEqual(len(chunk.audio), segmenter.max_samples)
        return chunks

    def test_chunks_join_up_exactly_within_the_limits(self):
        for interval in (1, 2, 3, 5, 10, 21, 22, 30):
            segmenter = PauseSegmenter(interval)
            self.assertAlmostEqual(segmenter.min_samples, seconds(0.6 * interval), delta=640)
            self.assertAlmostEqual(segmenter.max_samples, seconds(min(1.4 * interval, 30)), delta=640)
            for audio in (talk(70), talk(33.3)[:-7], talk(20).astype(np.float32) / 32768,
                          RNG.integers(-32768, 32767, seconds(41) + 11, dtype=np.int16)):
                self.check_split(audio, interval)

    def test_real_recording_joins_up_exactly(self):
        path = os.environ.get("SEGMENTER_TEST_WAV")
        if not path:
            self.skipTest("Set SEGMENTER_TEST_WAV to a 16 kHz mono recording")
        with wave.open(path) as recording:
            self.assertEqual((recording.getframerate(), recording.getnchannels()), (SAMPLE_RATE, 1))
            audio = np.frombuffer(recording.readframes(recording.getnframes()), np.int16)
        for interval in (1, 3, 5, 10, 30):
            self.check_split(audio, interval)

    def test_short_and_empty_input(self):
        self.assertEqual(self.check_split(np.zeros(0, np.int16), 5), [])
        for count in (1, 319, 321, seconds(1.7)):
            self.assertEqual(len(self.check_split(talk(2)[:count], 5)), 1)

    def test_cut_lands_in_the_pause(self):
        for pause_at in (3.5, 4.2, 5.0, 6.0):
            audio = speech((pause_at, True), (0.6, False), (6, True))
            cut = PauseSegmenter(5).next_cut(audio) / SAMPLE_RATE
            self.assertGreater(cut, pause_at)
            self.assertLess(cut, pause_at + 0.6)
        # A loud noisy background still has audible pauses
        noisy = speech((4.4, True), (0.5, False), (6, True), level=0.3, floor=0.05)
        self.assertAlmostEqual(PauseSegmenter(5).next_cut(noisy) / SAMPLE_RATE, 4.6, delta=0.3)

    def test_no_pause_cuts_at_the_quietest_point_near_the_limit(self):
        audio = speech((12, True)).astype(np.float32)
        audio[seconds(6.1):seconds(6.2)] *= 0.05
        self.assertAlmostEqual(PauseSegmenter(5).next_cut(audio.astype(np.int16)) / SAMPLE_RATE, 6.15, delta=0.06)

    def test_silence_and_steady_noise_keep_the_interval(self):
        hum = (8000 * np.sin(2 * np.pi * 100 * np.arange(seconds(23)) / SAMPLE_RATE)).astype(np.int16)
        for audio in (np.zeros(seconds(23), np.int16), np.full(seconds(23), 500, np.int16), hum,
                      RNG.normal(0, 3000, seconds(23)).astype(np.int16)):
            lengths = [len(c.audio) for c in self.check_split(audio, 5)]
            self.assertEqual(lengths[:-1], [seconds(5)] * (len(lengths) - 1))

    def test_result_does_not_depend_on_how_audio_arrives(self):
        audio = talk(40)
        expected = [c.end for c in PauseSegmenter(5).split(audio)][:-1]
        for step in (1600, 777, 50000):
            segmenter, start, end, cuts = PauseSegmenter(5), 0, 0, []
            while len(cuts) < len(expected):
                cut = segmenter.next_cut(audio[start:end])
                if cut is None:
                    self.assertLess(end, len(audio))
                    end = min(end + step, len(audio))
                else:
                    start += cut
                    cuts.append(start)
            self.assertEqual(cuts, expected)

    def test_finding_the_cut_is_cheap(self):
        audio = talk(120)
        started = time.perf_counter()
        chunks = list(PauseSegmenter(5).split(audio))
        self.assertLess((time.perf_counter() - started) / len(chunks), 0.05)


class ReaderTests(unittest.TestCase):
    def read_all(self, reader, interval, **kwargs):
        segmenter, chunks = PauseSegmenter(interval), []
        while True:
            chunk = reader.read_chunk(seconds(interval), seconds(3 * interval), seconds(30),
                                      segmenter=segmenter, **kwargs)
            if chunk is None:
                return chunks
            chunks.append(chunk)

    def test_recording_is_complete_with_exact_offsets(self):
        audio = talk(95)[:-123]
        for interval in (1, 5, 30):
            chunks = self.read_all(PcmReader(io.BytesIO(audio.tobytes()), recording=True), interval)
            position = 0
            for chunk in chunks:
                self.assertEqual((chunk.start, chunk.end - chunk.start, chunk.dropped),
                                 (position, len(chunk.audio), 0))
                np.testing.assert_array_equal((chunk.audio * 32768).astype(np.int16), audio[chunk.start:chunk.end])
                position = chunk.end
            self.assertEqual(position, len(audio))
            self.assertEqual([c.end for c in chunks], [c.end for c in PauseSegmenter(interval).split(audio)])

    def test_live_chunk_is_returned_as_soon_as_the_pause_is_heard(self):
        pipe = LivePipe()
        reader, segmenter = PcmReader(pipe), PauseSegmenter(5)
        audio = speech((4, True), (0.6, False), (4, True))
        pipe.feed(audio[:seconds(4.6)])      # well short of the 7 s limit
        chunk = reader.read_chunk(seconds(5), seconds(15), seconds(30), segmenter=segmenter)
        self.assertTrue(seconds(4) < chunk.end < seconds(4.6))
        pipe.feed(audio[seconds(4.6):])
        pipe.end()
        last = reader.read_chunk(seconds(5), seconds(15), seconds(30), segmenter=segmenter)
        self.assertEqual((last.start, last.end), (chunk.end, len(audio)))
        self.assertIsNone(reader.read_chunk(seconds(5), seconds(15), seconds(30), segmenter=segmenter))

    def test_live_merges_when_behind_and_skips_when_far_behind(self):
        audio = talk(60)
        for buffered, dropped in ((20, 0), (40, 35)):
            pipe = LivePipe()
            reader, segmenter = PcmReader(pipe), PauseSegmenter(5)
            pipe.feed(audio[:seconds(buffered)])
            wait_buffered(reader, seconds(buffered))
            chunk = reader.read_chunk(seconds(5), seconds(15), seconds(30), segmenter=segmenter)
            self.assertEqual((chunk.dropped, chunk.start), (seconds(dropped), seconds(dropped)))
            if dropped:
                self.assertEqual(chunk.end, seconds(buffered))
            else:
                self.assertTrue(seconds(10) < chunk.end <= seconds(15))
            pipe.feed(audio[seconds(buffered):])
            pipe.end()
            position = chunk.end
            for following in self.read_all(reader, 5):
                self.assertEqual(following.start - following.dropped, position)
                np.testing.assert_array_equal((following.audio * 32768).astype(np.int16),
                                              audio[following.start:following.end])
                position = following.end
            self.assertEqual(position, len(audio))

    def test_stop_ends_the_wait(self):
        pipe = LivePipe()
        reader = PcmReader(pipe)
        pipe.feed(talk(2))
        self.assertIsNone(reader.read_chunk(seconds(5), seconds(15), segmenter=PauseSegmenter(5),
                                            should_stop=lambda: reader.buffered_seconds >= 2))
        pipe.end()


class Recorder:
    def __init__(self):
        self.lengths = []

    def transcribe(self, audio, **kwargs):
        self.lengths.append(len(audio))
        return ([SimpleNamespace(text=f"Caption {len(self.lengths)}", start=0, end=1, avg_logprob=-0.1)],
                SimpleNamespace(language="en"))


class AppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    @unittest.skipUnless(shutil.which("ffmpeg"), "Requires FFmpeg on PATH")
    def test_saved_times_match_the_audio_in_both_apps(self):
        audio = talk(48)
        expected = {True: [c.end for c in PauseSegmenter(5).split(audio)],
                    False: list(range(seconds(5), seconds(46), seconds(5))) + [len(audio)]}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "talk.wav"
            with wave.open(str(path), "wb") as fixture:
                fixture.setnchannels(1)
                fixture.setsampwidth(2)
                fixture.setframerate(SAMPLE_RATE)
                fixture.writeframes(audio.tobytes())
            for app in ("cli", "gui"):
                for enabled in (True, False):
                    with self.subTest(app=app, enabled=enabled):
                        self.check_app(path, app, enabled, expected[enabled])

    def check_app(self, path, app, enabled, ends):
        folder, model = path.parent / f"{app}-{enabled}", Recorder()
        config = dict(url=str(path), direct_url=True, task="transcribe", interval=5, use_vad=False,
                      faster_whisper_args={"model_id": "tiny"}, save_transcripts=True, cut_at_pauses=enabled,
                      transcript_folder=str(folder), transcript_format="json")
        if app == "cli":
            with patch("translator.setup_models", return_value=(model, None)), \
                    patch("translator.TranscriptLogger"), patch("translator.setup_logging"), \
                    patch("translator.close_session_logging"):
                self.assertEqual(translator.main(**config), 0)
        else:
            worker, errors = AudioWorker(config), []
            worker.error_occurred.connect(errors.append)
            with patch("gui.audio_worker.load_faster_whisper_model", return_value=(model, "cpu")):
                worker.run()
            self.assertFalse(errors, errors)
        entries = json.loads(next(folder.glob("*.json")).read_text("utf-8"))["entries"]
        self.assertEqual([round(e["end_seconds"] * SAMPLE_RATE) for e in entries], ends)
        self.assertEqual([round(e["start_seconds"] * SAMPLE_RATE) for e in entries], [0] + ends[:-1])
        self.assertEqual(model.lengths, list(np.diff([0] + ends)))

    def test_times_carry_on_after_a_reconnect(self):
        entries = []
        saved = SimpleNamespace(add_transcript_entry=lambda *args, **times: entries.append(
            (times["start_seconds"], times["end_seconds"])))
        config = {"interval": 5, "history_buffer_size": 0, "language": "en", "decode_options": {}}
        model, audio = Recorder(), talk(24)
        with patch("translator.TranscriptLogger"):
            for _ in range(2):
                process = SimpleNamespace(stdout=io.BytesIO(audio.tobytes()))
                self.assertTrue(translator.handle_audio_stream(process, model, None, config, {"model_id": "tiny"}, saved))
        self.assertEqual(entries[0][0], 0)
        self.assertEqual([start for start, _ in entries[1:]], [end for _, end in entries[:-1]])
        self.assertAlmostEqual(entries[-1][1], sum(model.lengths) / SAMPLE_RATE)

    def test_checkbox_is_saved_and_reaches_the_worker(self):
        settings = temporary_settings()
        window = MainWindow(settings=settings)
        self.addCleanup(window.close)
        self.assertTrue(window.get_config()["cut_at_pauses"])
        window.pause_cut_check.setChecked(False)
        self.assertFalse(window.get_config()["cut_at_pauses"])
        window.save_settings()
        restored = MainWindow(settings=settings)
        self.addCleanup(restored.close)
        self.assertFalse(restored.pause_cut_check.isChecked())

    def test_command_line_flag(self):
        for extra, enabled in (([], True), (["--disable_pause_cutting"], False)):
            with patch.object(sys, "argv", ["translator.py", "example.wav", *extra]), \
                    patch("translator.main", return_value=0) as main:
                translator.cli()
            self.assertIs(main.call_args.kwargs["cut_at_pauses"], enabled)


if __name__ == "__main__":
    unittest.main()
