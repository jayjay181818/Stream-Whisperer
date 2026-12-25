"""The transcription loop shared by the GUI and the CLI: audio in, captions out.

No Qt and no printing. Each app supplies the reader, the model call and a few callbacks, and
decides what to do with each caption.
"""

from typing import NamedTuple, Optional

import numpy as np

from core.audio_reader import SAMPLE_RATE
from core.repetition import drop_false_repeats
from core.segmenter import PauseSegmenter
from core.utils import confidence_from_logprobs

MAX_CONSECUTIVE_ERRORS = 5  # failed chunks in a row before the session stops
MAX_MERGED_INTERVALS = 3    # process up to this many intervals in one model call when behind
MAX_CHUNK_SECONDS = 30      # Whisper's context window
MAX_LAG_SECONDS = 30        # beyond this backlog, skip old audio and resume at live
LANGUAGE_LOCK_CHUNKS = 3    # consecutive agreeing detections before the language is locked


class RingBuffer:
    def __init__(self, size):
        self.size = size
        self.data = []
        self.full = False
        self.cur = 0

    def append(self, x):
        if self.size <= 0:
            return
        if self.full:
            self.data[self.cur] = x
            self.cur = (self.cur + 1) % self.size
        else:
            self.data.append(x)
            if len(self.data) == self.size:
                self.full = True

    def get_all(self):
        """ Get all elements in chronological order from oldest to newest. """
        all_data = []
        for i in range(len(self.data)):
            idx = (i + self.cur) % self.size
            all_data.append(self.data[idx])
        return all_data

    def has_repetition(self):
        prev = None
        for elem in self.get_all():
            if elem == prev:
                return True
            prev = elem
        return False

    def clear(self):
        self.data = []
        self.full = False
        self.cur = 0


class LanguageLock:
    """
    Stops auto-detection once LANGUAGE_LOCK_CHUNKS consecutive speech chunks agree.

    Detection runs an extra encoder pass per chunk, roughly doubling CPU time. Keep one lock for
    a whole session, so a reconnect doesn't start detection again.
    """

    def __init__(self, enabled, report=lambda message: None):
        self.enabled = enabled
        self.language: Optional[str] = None
        self._recent = []
        self._report = report

    def update(self, language, text):
        if not self.enabled or self.language or not language or not text.strip():
            return
        self._recent = (self._recent + [language])[-LANGUAGE_LOCK_CHUNKS:]
        if len(self._recent) == LANGUAGE_LOCK_CHUNKS and len(set(self._recent)) == 1:
            self.language = language
            self._report(f"Language locked to '{language}' (auto-detection off for this session)")


class Decoded(NamedTuple):
    """One model call."""
    text: str
    language: str
    confidence: float = -1.0  # 0-1, or -1 when the backend gives none
    context: str = ""         # text reliable enough to prompt the next call with
    reliable: bool = True     # False drops the context, which would otherwise cause loops


class Caption(NamedTuple):
    text: str                 # empty for silence
    language: str
    confidence: float
    start: float              # seconds since this connection's audio began
    end: float
    audio: np.ndarray         # what the model heard, for a second pass


def decode_faster_whisper(model, audio, language, options):
    segments, info = model.transcribe(audio, language=language, **options)
    segments = list(segments)
    text = "".join(segment.text for segment in drop_false_repeats(segments))
    return Decoded(text, language or info.language, confidence_from_logprobs(
        [(segment.end - segment.start, segment.avg_logprob) for segment in segments]), text)


def decoded_from_whisper(result, language):
    """Read the dict OpenAI Whisper returns. The whisper.cpp adapter's has no segments."""
    text = result.get("text", "")
    language = language or result.get("language") or ""
    if "segments" not in result:
        return Decoded(text, language, context=text)
    segments = result["segments"]
    reliable = [s["temperature"] < 0.5 and s["no_speech_prob"] < 0.6 for s in segments]
    confidence = confidence_from_logprobs(
        [(s["end"] - s["start"], s["avg_logprob"]) for s in segments if "avg_logprob" in s])
    return Decoded(text, language, confidence,
                   "".join(s["text"] for s, good in zip(segments, reliable) if good), all(reliable))


def normalize_language(language):
    """Backends report a code, a name, or a tuple starting with one."""
    if isinstance(language, (tuple, list)):
        language = language[0] if language else ""
    language = str(language or "").strip("()[] ").lower()
    return "en" if language == "english" or language.startswith("en-") else language


def skipped_audio_message(chunk):
    return f"Falling behind: skipped {chunk.dropped / SAMPLE_RATE:.0f}s of audio to catch up to live"


def transcribe_chunks(reader, decode, *, interval, monitor, history_seconds=0, language=None, lock=None, vad=None,
                      recording=False, cut_at_pauses=True, merged_intervals=MAX_MERGED_INTERVALS,
                      max_lag_seconds=MAX_LAG_SECONDS, should_stop=lambda: False, report=lambda message: None,
                      on_chunk=lambda chunk: None, on_processed=lambda: None):
    """
    Yield a Caption for each chunk of audio until the stream ends or should_stop().

    decode(audio, language, prefix) runs the model and returns a Decoded. on_chunk runs before a
    chunk is processed, on_processed after its caption has been handled.

    A failed chunk is reported and skipped, up to MAX_CONSECUTIVE_ERRORS in a row. A recording
    stops on the first one, because its transcript must not have a silent gap.
    """
    monitor.target_interval = interval
    recent_audio = RingBuffer(history_seconds // interval + 1)
    recent_text = RingBuffer(history_seconds // interval)

    # The reader drains ffmpeg on its own thread. When behind, several intervals go into one
    # model call. Beyond max_lag_seconds of backlog, skip ahead to live.
    interval_samples = interval * SAMPLE_RATE
    max_samples = int(max(interval, min(interval * merged_intervals, MAX_CHUNK_SECONDS)) * SAMPLE_RATE)
    segmenter = PauseSegmenter(interval) if cut_at_pauses else None
    errors = 0

    def forget():
        recent_audio.clear()
        recent_text.clear()

    while not should_stop():
        chunk = reader.read_chunk(interval_samples, max_samples, max_lag_seconds * SAMPLE_RATE,
                                  should_stop=should_stop, segmenter=segmenter)
        if chunk is None:
            return
        on_chunk(chunk)
        if chunk.dropped:
            report(skipped_audio_message(chunk))
        monitor.start_processing()
        start, end = chunk.start / SAMPLE_RATE, chunk.end / SAMPLE_RATE
        try:
            if vad is not None and vad.no_speech(chunk.audio):
                caption = Caption("", "", -1.0, start, end, chunk.audio)
            else:
                recent_audio.append(chunk.audio)
                heard = recent_audio.get_all()
                audio = heard[0] if len(heard) == 1 else np.concatenate(heard)
                result = decode(audio, language or (lock.language if lock else None),
                                "".join(recent_text.get_all()))
                caption = Caption(result.text or "", normalize_language(language or result.language),
                                  result.confidence, start, end, audio)
                recent_text.append(result.context)
                if not result.reliable or recent_text.has_repetition():
                    forget()
                # Silence doesn't reset this, or a broken model would go unnoticed in a quiet stream
                errors = 0
        except (ConnectionError, TimeoutError):
            raise
        except Exception as exc:
            if should_stop():
                return
            if recording:
                raise RuntimeError(f"Recording transcription interrupted: {exc}") from exc
            errors += 1
            if errors >= MAX_CONSECUTIVE_ERRORS:
                raise RuntimeError(f"Transcription failed {MAX_CONSECUTIVE_ERRORS} times in a row: {exc}") from exc
            report(f"Skipped {end - start:.0f}s of audio, transcription error "
                   f"({errors}/{MAX_CONSECUTIVE_ERRORS}): {exc}")
            # The audio that failed must not go to the model again as context
            forget()
            continue

        if lock and not language:
            lock.update(caption.language, caption.text)
        yield caption
        monitor.end_processing(len(chunk.audio) / SAMPLE_RATE, chunk.ready_time,
                               chunk.backlog / SAMPLE_RATE, chunk.end / SAMPLE_RATE)
        on_processed()
