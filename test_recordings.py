"""Decode a ten-minute fixture through real FFmpeg and both application entry points."""

import json
from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import wave

import numpy as np

from core.audio_reader import SAMPLE_RATE
from gui.audio_worker import AudioWorker
import translator


class SampleCounter:
    """Stand in for the model and check every sample's position in the recording."""

    def __init__(self):
        self.count = 0
        self.mismatches = 0

    def transcribe(self, audio, **kwargs):
        expected = np.arange(self.count, self.count + len(audio)) // SAMPLE_RATE + 1
        self.mismatches += np.count_nonzero(audio * 32768 != expected)
        self.count += len(audio)
        segment = SimpleNamespace(text=f"Caption {self.count}", start=0, end=len(audio) / SAMPLE_RATE,
                                  avg_logprob=-0.1)
        return [segment], SimpleNamespace(language="en")


@unittest.skipUnless(shutil.which("ffmpeg"), "Requires FFmpeg on PATH")
class RecordingTests(unittest.TestCase):
    def test_ten_minutes_and_short_tail_are_decoded_once_from_start_to_finish(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "long sample.wav"
            with wave.open(str(path), "wb") as fixture:
                fixture.setnchannels(1)
                fixture.setsampwidth(2)
                fixture.setframerate(SAMPLE_RATE)
                for second in range(600):
                    fixture.writeframesraw(np.full(SAMPLE_RATE, second + 1, dtype="<i2").tobytes())
                fixture.writeframes(np.full(1234, 601, dtype="<i2").tobytes())
            for app in ("cli", "gui"):
                for cut_at_pauses in (True, False):
                    with self.subTest(app=app, cut_at_pauses=cut_at_pauses):
                        self.check_session(path, app, cut_at_pauses)

    def check_session(self, path, app, cut_at_pauses):
        folder = path.parent / f"{app}-{cut_at_pauses}"
        model = SampleCounter()
        config = dict(url=str(path), direct_url=True, task="transcribe", interval=5, use_vad=False,
                      faster_whisper_args={"model_id": "tiny"}, save_transcripts=True,
                      transcript_folder=str(folder), transcript_format="json", cut_at_pauses=cut_at_pauses)
        if app == "cli":
            with patch("translator.setup_models", return_value=(model, None)), \
                    patch("translator.TranscriptLogger"), patch("translator.setup_logging"), \
                    patch("translator.close_session_logging"), patch("translator.wait_for_retry_delay", return_value=False) as retry:
                self.assertEqual(translator.main(**config), 0)
        else:
            worker = AudioWorker(config)
            errors = []
            worker.error_occurred.connect(errors.append)
            with patch("gui.audio_worker.load_faster_whisper_model", return_value=(model, "cpu")), \
                    patch("gui.audio_worker.wait_for_retry_delay", return_value=False) as retry:
                worker.run()
            self.assertFalse(errors, errors)

        retry.assert_not_called()
        self.assertEqual(model.count, 600 * SAMPLE_RATE + 1234)
        self.assertEqual(model.mismatches, 0)
        files = list(folder.glob("*.json"))
        self.assertEqual(len(files), 1)
        entries = json.loads(files[0].read_text("utf-8"))["entries"]
        # Pause cutting keeps the 77 ms tail with the last chunk instead of captioning it alone
        self.assertEqual([e["start_seconds"] for e in entries], list(range(0, 600 if cut_at_pauses else 601, 5)))
        self.assertEqual(entries[-1]["end_seconds"], 600 + 1234 / SAMPLE_RATE)


if __name__ == "__main__":
    unittest.main()
