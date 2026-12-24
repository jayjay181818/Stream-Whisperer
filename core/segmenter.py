"""
Choose where to cut 16 kHz audio so chunks end in pauses instead of mid-word.

Pure logic with no threads and no Qt. The caller passes the audio buffered since the last
cut and gets back how many samples belong to the next chunk, so chunks always join up to
exactly the input. The decision only depends on the audio, not on how it arrives, and is
made as soon as a good pause has been heard, so captions don't wait for the upper limit.
"""

from typing import Iterator, NamedTuple, Optional

import numpy as np

SAMPLE_RATE = 16000
MAX_CHUNK_SECONDS = 30        # Whisper's window, and the most a recording buffers

MIN_FACTOR, MAX_FACTOR = 0.6, 1.4    # allowed chunk length relative to the interval

FRAME_SECONDS = 0.02
CHECK_FRAMES = 5              # look for a cut every 100 ms of audio
SILENCE_DB = -60.0            # a chunk that never gets louder than this is silent
FLAT_RANGE_DB = 3.0           # less variation than this is steady noise: nothing to find
PAUSE_LEVEL = 0.25            # a pause is in the lowest quarter of the chunk's level range
EARLY_PAUSE_SECONDS = 0.5     # pause needed at the lower limit...
PAUSE_SECONDS = 0.2           # ...falling to this at the interval and beyond
QUIET_WINDOW_FRAMES = 5       # smoothing when picking the quietest point


class Segment(NamedTuple):
    audio: np.ndarray
    start: int                # index of the first sample in the input
    end: int                  # index after the last sample


class PauseSegmenter:
    def __init__(self, interval: float, sample_rate: int = SAMPLE_RATE):
        self.frame = int(sample_rate * FRAME_SECONDS)
        per_second = sample_rate / self.frame
        most = MAX_CHUNK_SECONDS * per_second
        self._target = max(1, int(min(interval * per_second, most)))
        self._low = max(1, int(self._target * MIN_FACTOR))
        self._high = max(self._target, int(min(self._target * MAX_FACTOR, most)))
        self._early = EARLY_PAUSE_SECONDS * per_second
        self._late = PAUSE_SECONDS * per_second
        self.min_samples = self._low * self.frame
        self.target_samples = self._target * self.frame
        self.max_samples = self._high * self.frame
        self.reset()

    def reset(self):
        """Forget the current chunk. Needed when the caller drops or takes audio itself."""
        self._levels = np.zeros(0, dtype=np.float32)   # dB per frame since the last cut
        self._checked = self._low - 1

    def next_cut(self, audio: np.ndarray) -> Optional[int]:
        """
        Length in samples of the next chunk, or None if more audio is needed.

        `audio` is everything since the last cut (int16 or float). It may grow between
        calls. A result always comes by the time it holds `max_samples`.
        """
        self._measure(audio)
        while self._checked < min(len(self._levels), self._high):
            self._checked += 1
            now = self._checked
            if now not in (self._target, self._high) and (now - self._low) % CHECK_FRAMES:
                continue
            cut = self._cut_at(now)
            if cut is not None:
                self.reset()
                return cut * self.frame
        return None

    def merged_cut(self, audio: np.ndarray) -> int:
        """Cut near the end of `audio`, for taking several intervals at once when behind."""
        self.reset()
        self._measure(audio, limit=len(audio) // self.frame)
        levels = self._levels
        self.reset()
        first = len(levels) - (self._high - self._low)
        if first < self._low:
            return len(audio)
        threshold = self._pause_threshold(levels)
        pause = None if threshold is None else self._longest_pause(levels, threshold, first)
        if pause and pause[1] - pause[0] >= self._late:
            return max(first, sum(pause) // 2) * self.frame
        return len(audio) if threshold is None else self._quietest(levels, first) * self.frame

    def split(self, audio: np.ndarray) -> Iterator[Segment]:
        """Cut a complete signal. The last segment holds whatever is left."""
        self.reset()
        start = 0
        while len(audio) - start > self.max_samples:
            end = start + self.next_cut(audio[start:start + self.max_samples])
            yield Segment(audio[start:end], start, end)
            start = end
        if start < len(audio):
            yield Segment(audio[start:], start, len(audio))

    def _measure(self, audio, limit=None):
        """Add levels for frames that arrived since the last call."""
        done = len(self._levels)
        total = min(len(audio) // self.frame, self._high if limit is None else limit)
        if total <= done:
            return
        frames = np.asarray(audio[done * self.frame:total * self.frame])
        scale = 32768.0 if frames.dtype == np.int16 else 1.0
        frames = frames.astype(np.float32).reshape(-1, self.frame) / scale
        frames = frames - frames.mean(axis=1, keepdims=True)    # ignore a constant DC offset
        levels = 10 * np.log10(np.mean(frames * frames, axis=1) + 1e-8)
        self._levels = np.concatenate((self._levels, levels))

    def _cut_at(self, now):
        """Cut position in frames, judged only on the first `now` frames, or None to wait."""
        levels = self._levels[:now]
        threshold = self._pause_threshold(levels)
        if threshold is None:
            # Silence or steady noise: every point is as good, so keep the user's interval
            return self._target if now >= self._target else None
        pause = self._longest_pause(levels, threshold, self._low)
        if pause:
            early = max(0.0, (self._target - now) / max(1, self._target - self._low))
            if pause[1] - pause[0] >= self._late + early * (self._early - self._late):
                return max(self._low, sum(pause) // 2)
        return self._quietest(levels, self._target) if now >= self._high else None

    @staticmethod
    def _pause_threshold(levels):
        """Level below which a frame is a pause, or None for silence and steady noise."""
        quiet, loud = np.percentile(levels, (10, 97))
        if loud < SILENCE_DB or loud - quiet < FLAT_RANGE_DB:
            return None
        return quiet + PAUSE_LEVEL * (loud - quiet)

    @staticmethod
    def _longest_pause(levels, threshold, first):
        """(start, end) of the longest quiet run at or after frame `first`, or None."""
        quiet = np.concatenate(([False], levels[first:] <= threshold, [False]))
        edges = np.flatnonzero(quiet[1:] != quiet[:-1])
        if not len(edges):
            return None
        starts, ends = edges[::2] + first, edges[1::2] + first
        best = int(np.argmax(ends - starts))
        return int(starts[best]), int(ends[best])

    @staticmethod
    def _quietest(levels, first):
        """Middle of the quietest short stretch at or after frame `first`."""
        window = min(QUIET_WINDOW_FRAMES, len(levels) - first)
        if window < 1:
            return len(levels)
        mean = np.convolve(levels[first:], np.ones(window) / window, mode="valid")
        return first + int(np.argmin(mean)) + (window + 1) // 2
