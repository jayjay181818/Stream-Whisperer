"""
Streaming transcription (experimental).

Instead of transcribing fixed chunks, re-transcribe a growing audio buffer every step
and commit words once two consecutive passes agree on them ("LocalAgreement-2", as in
Macháček et al., whisper_streaming). Words are shown about one to two steps after they
are spoken rather than after a whole chunk has been collected.

Requires a faster-whisper model (word timestamps).
"""

import math
import re
from typing import List, NamedTuple, Optional

import numpy as np

SAMPLE_RATE = 16000


class Word(NamedTuple):
    start: float  # seconds since the stream started
    end: float
    text: str     # as produced by Whisper, usually with a leading space


def _norm(text: str) -> str:
    return re.sub(r"[^\w']", "", text.lower())


def _cut_off(word: Word) -> bool:
    return word.text.rstrip().endswith(('-', '—'))


def ends_sentence(word: Word) -> bool:
    return word.text.rstrip().endswith(('.', '?', '!', '。', '？', '！'))


class StreamingTranscriber:
    def __init__(self, model, language: Optional[str] = None, task: str = "transcribe",
                 beam_size: int = 5, trim_seconds: float = 15.0, max_buffer_seconds: float = 30.0,
                 prompt_chars: int = 200):
        self.model = model
        self.language = language            # forced language, or None to auto-detect
        self.task = task
        self.beam_size = beam_size
        self.trim_seconds = trim_seconds
        self.max_buffer_seconds = max_buffer_seconds
        self.prompt_chars = prompt_chars

        self.audio = np.zeros(0, dtype=np.float32)
        self.offset = 0.0                   # stream time of self.audio[0]
        self.hypothesis: List[Word] = []    # latest pass, not yet confirmed
        self.committed: List[Word] = []     # recent captions needed for overlap and conditioning
        self.detected_language = ""
        self.last_confidence = -1.0

    @property
    def buffered_seconds(self) -> float:
        return len(self.audio) / SAMPLE_RATE

    @property
    def has_pending(self) -> bool:
        return bool(self.hypothesis) or len(self.audio) > 0

    def insert_audio(self, audio: np.ndarray):
        self.audio = np.concatenate((self.audio, audio.astype(np.float32, copy=False)))

    def skip_audio(self, seconds: float):
        """Advance stream time for audio that was not inserted (e.g. silence)."""
        self.offset += seconds

    def process(self) -> List[Word]:
        """Transcribe the buffer and return newly confirmed words."""
        new = self._new_words(self._transcribe())
        # Whisper marks a word cut off by the end of the buffer with a trailing hyphen
        # ("kind of-"); don't confirm it until more audio shows how it continues
        confirmable = new[:-1] if new and _cut_off(new[-1]) else new
        agreed = []
        for previous, current in zip(self.hypothesis, confirmable):
            if _norm(previous.text) != _norm(current.text):
                break
            agreed.append(current)
        self.hypothesis = new[len(agreed):]
        self.committed.extend(agreed)

        if self.buffered_seconds > self.max_buffer_seconds:
            # Passes keep disagreeing (e.g. music): commit what we have rather than grow forever
            return agreed + self.flush()
        self._trim()
        self._prune_history()
        return agreed

    def flush(self, keep_seconds: float = 0.0) -> List[Word]:
        """
        Commit the pending hypothesis (end of utterance or stream) and clear the buffer,
        keeping the last `keep_seconds` of audio in case a word is just starting.
        """
        pending = self.hypothesis
        if pending and _cut_off(pending[-1]):
            last = pending[-1]
            pending = pending[:-1] + [last._replace(text=last.text.rstrip().rstrip('-—'))]
        self.committed.extend(pending)
        self.hypothesis = []
        keep = min(len(self.audio), int(keep_seconds * SAMPLE_RATE))
        self.offset += (len(self.audio) - keep) / SAMPLE_RATE
        self.audio = self.audio[len(self.audio) - keep:] if keep else np.zeros(0, dtype=np.float32)
        self._prune_history()
        return pending

    def tail(self, seconds: float) -> np.ndarray:
        """The most recent `seconds` of buffered audio."""
        return self.audio[-int(seconds * SAMPLE_RATE):]

    def _prune_history(self):
        """Retain buffered words, enough preceding text for the prompt and the overlap tail."""
        if len(self.committed) <= 5:
            return
        chars = 0
        for index in range(len(self.committed) - 1, -1, -1):
            word = self.committed[index]
            if word.end <= self.offset + 0.01:
                chars += len(word.text)
            if chars >= self.prompt_chars:
                del self.committed[:min(index, len(self.committed) - 5)]
                break

    def _prompt(self) -> Optional[str]:
        # Text already scrolled out of the buffer conditions the next pass
        text = "".join(w.text for w in self.committed if w.end <= self.offset + 0.01)
        return (text[-self.prompt_chars:].strip() or None) if self.prompt_chars > 0 else None

    def _transcribe(self) -> List[Word]:
        segments, info = self.model.transcribe(
            self.audio,
            language=self.language,
            task=self.task,
            beam_size=self.beam_size,
            word_timestamps=True,
            initial_prompt=self._prompt(),
            condition_on_previous_text=False,
            vad_filter=False,
        )
        words, scores = [], []
        for segment in segments:
            scores.append((max(segment.end - segment.start, 0.0), segment.avg_logprob))
            for w in segment.words or []:
                words.append(Word(self.offset + w.start, self.offset + w.end, w.word))
        self.detected_language = self.language or info.language
        total = sum(d for d, _ in scores)
        if scores:
            mean = sum(d * lp for d, lp in scores) / total if total > 0 else sum(lp for _, lp in scores) / len(scores)
            self.last_confidence = math.exp(mean)
        return words

    def _new_words(self, words: List[Word]) -> List[Word]:
        """Drop words that belong to already-committed audio."""
        committed_end = self.committed[-1].end if self.committed else -1.0
        # Word boundaries jitter between passes; judge by each word's midpoint
        words = [w for w in words if (w.start + w.end) / 2 > committed_end]
        # A repeated phrase after a pause is new speech. Only deduplicate a
        # matching committed tail whose timestamps overlap within normal jitter.
        if not words or words[0].start >= committed_end:
            return words
        tail = [_norm(w.text) for w in self.committed[-5:]]
        head = [_norm(w.text) for w in words[:5]]
        for n in range(min(len(tail), len(head)), 0, -1):
            if tail[-n:] == head[:n] and words[n - 1].end <= committed_end + 0.25:
                return words[n:]
        return words

    def _trim(self):
        """Keep the buffer short: cut it at the end of committed text once it gets long."""
        if self.buffered_seconds <= self.trim_seconds or not self.committed:
            return
        in_buffer = [w for w in self.committed if w.end > self.offset]
        if not in_buffer:
            return
        # Prefer a sentence end as the cut point; otherwise the last committed word
        cut = next((w.end for w in reversed(in_buffer) if ends_sentence(w)), in_buffer[-1].end)
        samples = int((cut - self.offset) * SAMPLE_RATE)
        if 0 < samples < len(self.audio):
            self.audio = self.audio[samples:]
            self.offset = cut
