"""
Background reader for ffmpeg's 16 kHz s16le PCM output.

Reading on a separate thread keeps the stream flowing while the model runs (otherwise
ffmpeg and Streamlink stall on full pipes), and timestamping each block lets callers
measure how far behind live they are. `read_chunk()` also implements the catch-up
policy: merge several intervals when behind, skip old audio when hopelessly behind.
"""

import threading
import time
from collections import deque
from typing import Callable, NamedTuple, Optional

import numpy as np

SAMPLE_RATE = 16000
BYTES_PER_SAMPLE = 2


class AudioChunk(NamedTuple):
    audio: np.ndarray    # float32 samples in [-1, 1]
    start: int           # index of the first sample since the stream started
    end: int             # index after the last sample
    ready_time: float    # time.monotonic() when the last sample arrived
    backlog: int         # samples still buffered after this chunk
    dropped: int         # samples skipped right before this chunk to catch up


class PcmReader:
    def __init__(self, pipe, sample_rate: int = SAMPLE_RATE, block_seconds: float = 0.1,
                 *, recording: bool = False, stall_seconds: Optional[float] = None):
        self.sample_rate = sample_rate
        self._pipe = pipe
        self.recording = recording
        self._closed = False
        # A live input that delivers nothing for this long is treated as ended, so the
        # caller reconnects. Recordings may be slow or held back, so they never time out.
        self._stall_seconds = None if recording else stall_seconds
        self._last_data = time.monotonic()
        # Recordings can decode hundreds of times faster than playback. Apply
        # backpressure instead of discarding audio or buffering the entire file.
        self._capacity = 30 * sample_rate * BYTES_PER_SAMPLE
        self._block_bytes = int(sample_rate * block_seconds) * BYTES_PER_SAMPLE
        self._cond = threading.Condition()
        self._buffer = bytearray()
        self._buffer_start = 0        # sample index of self._buffer[0]
        self._arrivals = deque()      # (end sample index, arrival time) per block read
        self._eof = False
        self.start_time: Optional[float] = None  # arrival time of the first block
        self._thread = threading.Thread(target=self._run, daemon=True, name="pcm-reader")
        self._thread.start()

    def _run(self):
        try:
            while True:
                with self._cond:
                    while self.recording and not self._closed and len(self._buffer) >= self._capacity:
                        self._cond.wait()
                    if self._closed:
                        break
                data = self._pipe.read(self._block_bytes)
                if not data:
                    break
                now = time.monotonic()
                with self._cond:
                    if self.start_time is None:
                        self.start_time = now
                    self._last_data = now
                    self._buffer.extend(data)
                    self._arrivals.append((self._buffer_start + len(self._buffer) // BYTES_PER_SAMPLE, now))
                    self._cond.notify_all()
        except (OSError, ValueError):
            pass  # pipe closed while stopping
        finally:
            with self._cond:
                self._eof = True
                self._cond.notify_all()

    def close(self):
        """Release a producer waiting for buffer space. The process owns the pipe."""
        with self._cond:
            self._closed = True
            self._cond.notify_all()

    def _check_stall(self):
        if self._stall_seconds is not None and time.monotonic() - self._last_data >= self._stall_seconds:
            self._eof = True

    def wait_for_audio(self, should_stop=None):
        """Wait for real PCM. Spawning ffmpeg alone is not a successful connection."""
        with self._cond:
            while len(self._buffer) < BYTES_PER_SAMPLE:
                self._check_stall()
                if self._closed or self._eof or (should_stop and should_stop()):
                    return False
                self._cond.wait(0.1)
            return not self._closed and not (should_stop and should_stop())

    @property
    def buffered_seconds(self) -> float:
        with self._cond:
            return len(self._buffer) // BYTES_PER_SAMPLE / self.sample_rate

    def _arrival_time(self, sample_index: int) -> float:
        for end, arrived in self._arrivals:
            if end >= sample_index:
                return arrived
        return time.monotonic()

    def read_chunk(self, min_samples: int, max_samples: int, max_backlog_samples: Optional[int] = None,
                   should_stop: Optional[Callable[[], bool]] = None,
                   min_tail_samples: int = SAMPLE_RATE, segmenter=None) -> Optional[AudioChunk]:
        """
        Wait for at least `min_samples` and return up to `max_samples` of the oldest audio.

        When more than `max_backlog_samples` are waiting, everything except the newest
        `min_samples` is skipped so processing resumes at live. At end of stream a final
        partial chunk is returned if it has at least `min_tail_samples`.
        With a `core.segmenter.PauseSegmenter`, chunks end in a pause near `min_samples`
        instead of at exactly that length; the merge, skip and tail rules stay the same.
        Returns None at end of stream or when `should_stop()` becomes true.
        """
        if self.recording:
            if min_samples * BYTES_PER_SAMPLE > self._capacity:
                raise ValueError("Recording intervals must be at most 30 seconds")
            max_samples = min_samples
            max_backlog_samples = None
            min_tail_samples = 1
        with self._cond:
            while True:
                if self._closed or (should_stop and should_stop()):
                    return None
                available = len(self._buffer) // BYTES_PER_SAMPLE
                if segmenter is None:
                    if available >= min_samples:
                        break
                else:
                    take = self._pause_cut(segmenter, available, max_samples, max_backlog_samples)
                    if take:
                        break
                self._check_stall()
                if self._eof:
                    if available >= min_tail_samples:
                        take = available
                        break
                    return None
                self._cond.wait(0.1)

            dropped = 0
            if max_backlog_samples is not None and available > max_backlog_samples:
                dropped = available - min_samples
                self._consume(dropped)
                available -= dropped

            if segmenter is None or dropped:
                take = min(available, max_samples)
            if segmenter is not None:
                segmenter.reset()
            start = self._buffer_start
            # A bytearray slice already owns its data. Keep conversion outside
            # the lock so ffmpeg can continue filling the next chunk.
            raw = self._buffer[:take * BYTES_PER_SAMPLE]
            ready_time = self._arrival_time(start + take)
            self._consume(take)
            self._cond.notify_all()
            backlog = available - take

        audio = np.frombuffer(raw, np.int16).astype(np.float32)
        audio /= 32768.0
        return AudioChunk(audio, start, start + take, ready_time, backlog, dropped)

    def _pause_cut(self, segmenter, available, max_samples, max_backlog_samples):
        """Samples to take so the chunk ends in a pause, or None to wait for more audio."""
        if max_backlog_samples is not None and available > max_backlog_samples:
            return available    # read_chunk skips to the newest interval
        longest = segmenter.max_samples
        if available <= longest and self._eof:
            return None         # the rest is the final chunk
        if self.recording and available < longest:
            return None         # nobody is waiting, so see whether the recording ends first
        merge = available > longest and max_samples > longest
        size = min(available, max_samples if merge else longest)
        # One detached, read-only snapshot. A view onto the live bytearray
        # would prevent _consume() from resizing it.
        audio = np.frombuffer(self._buffer[:size * BYTES_PER_SAMPLE], np.int16)
        audio.flags.writeable = False
        return segmenter.merged_cut(audio) if merge else segmenter.next_cut(audio)

    def _consume(self, samples: int):
        del self._buffer[:samples * BYTES_PER_SAMPLE]
        self._buffer_start += samples
        while len(self._arrivals) > 1 and self._arrivals[0][0] <= self._buffer_start:
            self._arrivals.popleft()
