"""
Voice activity detection used to skip silent audio chunks before transcription.

Uses the Silero VAD model bundled with faster-whisper (ONNX Runtime, CPU), which is
~10-20x faster per chunk than the previous TorchScript model and does not need torch.
"""

import numpy as np

# Same decision rules as the previous detector: a chunk counts as speech if it
# contains at least one speech run of 250 ms or more.
_VAD_OPTIONS = dict(
    threshold=0.5,
    min_speech_duration_ms=250,
    min_silence_duration_ms=100,
    speech_pad_ms=30,
)


class VAD:
    def __init__(self):
        self.warning = None  # what to tell the user when the model can't be loaded
        try:
            from core.utils import import_faster_whisper
            import_faster_whisper()
            from faster_whisper.vad import VadOptions, get_speech_timestamps, get_vad_model
            get_vad_model()  # load the ONNX session now rather than on the first chunk
        except Exception as exc:
            # If the model is unavailable, do not block processing. The caller shows the warning.
            self._get_speech_timestamps = None
            self.warning = (
                "Voice detection could not be loaded, so silent parts will be transcribed too "
                f"({str(exc) or type(exc).__name__})."
            )
            return
        self._get_speech_timestamps = get_speech_timestamps
        self._options = VadOptions(**_VAD_OPTIONS)

    def no_speech(self, audio):
        if self._get_speech_timestamps is None:
            return False
        audio = np.asarray(audio, dtype=np.float32)
        return not self._get_speech_timestamps(audio, self._options)
