"""
Performance monitoring for Stream Whisperer.
Tracks transcription delay and provides metrics for performance visualization.
"""
import math
import time
from collections import deque
from dataclasses import dataclass
from typing import Optional
from datetime import datetime


@dataclass
class PerformanceMetrics:
    """Metrics for one processed audio chunk"""
    timestamp: float
    processing_time: float  # Seconds the model spent on the chunk
    audio_seconds: float    # Seconds of audio in the chunk
    delay: float            # Seconds from the chunk's last sample arriving to its caption
    backlog: float          # Seconds of audio still waiting after this chunk


class PerformanceMonitor:
    """Monitors and tracks performance metrics for the transcription process"""

    def __init__(self, window_size: int = 100):
        """
        Initialize performance monitor.

        Args:
            window_size: Number of recent metrics to keep for averaging
        """
        self.window_size = window_size
        self.metrics_history: deque = deque(maxlen=window_size)
        self.processing_start_time: Optional[float] = None
        self.target_interval: float = 5.0  # Expected processing interval in seconds
        # Stream position (seconds) at the end of each recent chunk, one per caption
        self.chunk_audio_ends: deque = deque(maxlen=window_size)

    def start_processing(self):
        """Mark the start of model work on a chunk"""
        self.processing_start_time = time.monotonic()

    def end_processing(self, audio_seconds: float, ready_time: Optional[float] = None,
                       backlog_seconds: float = 0.0, audio_end: Optional[float] = None):
        """
        Record a processed chunk.

        Args:
            audio_seconds: Length of the chunk's audio
            ready_time: time.monotonic() when the chunk's last sample arrived
            backlog_seconds: Audio still waiting to be processed
            audio_end: Stream position (seconds) at the end of the chunk
        """
        if self.processing_start_time is None:
            return
        now = time.monotonic()
        processing_time = now - self.processing_start_time
        delay = now - ready_time if ready_time is not None else processing_time
        self.metrics_history.append(PerformanceMetrics(
            timestamp=now,
            processing_time=processing_time,
            audio_seconds=audio_seconds,
            delay=max(0.0, delay),
            backlog=backlog_seconds,
        ))
        if audio_end is not None:
            self.chunk_audio_ends.append(audio_end)
        self.processing_start_time = None

    def get_current_delay(self) -> float:
        """Seconds between the latest chunk's audio arriving and its caption"""
        if not self.metrics_history:
            return 0.0
        return self.metrics_history[-1].delay

    def get_average_delay(self) -> float:
        """Get average delay over the metrics window"""
        if not self.metrics_history:
            return 0.0
        return sum(m.delay for m in self.metrics_history) / len(self.metrics_history)

    def get_processing_rate(self) -> float:
        """Get processing rate in chunks per second"""
        if len(self.metrics_history) < 2:
            return 0.0
        time_span = self.metrics_history[-1].timestamp - self.metrics_history[0].timestamp
        if time_span <= 0:
            return 0.0
        return len(self.metrics_history) / time_span

    def get_queue_size(self) -> int:
        """Audio chunks (of the target interval) waiting to be processed"""
        if not self.metrics_history:
            return 0
        return math.ceil(self.metrics_history[-1].backlog / max(self.target_interval, 1e-9))

    def get_real_time_factor(self) -> float:
        """Model time per second of audio (below 1.0 keeps up with the stream)"""
        audio = sum(m.audio_seconds for m in self.metrics_history)
        if audio <= 0:
            return 0.0
        return sum(m.processing_time for m in self.metrics_history) / audio

    def get_performance_score(self) -> int:
        """
        Get a performance score from 0-100 (100 is best performance).
        Half from processing speed (real-time factor), half from caption delay.
        """
        if not self.metrics_history:
            return 100
        return int(round(0.5 * self.get_processing_time_score() + 0.5 * self.get_delay_score()))

    def get_delay_score(self) -> int:
        """100 up to 1 s of delay, then 10 points lost per extra second"""
        if not self.metrics_history:
            return 100
        return int(max(0, min(100, 100 - max(0.0, self.get_current_delay() - 1.0) * 10)))

    def get_processing_time_score(self) -> int:
        """100 at half real time or faster, 50 at real time, 0 at 1.5x slower than real time"""
        if not self.metrics_history:
            return 100
        return int(max(0, min(100, 100 - (self.get_real_time_factor() - 0.5) * 100)))

    def get_average_processing_time(self) -> float:
        """Get average processing time in seconds"""
        if not self.metrics_history:
            return 0.0
        return sum(m.processing_time for m in self.metrics_history) / len(self.metrics_history)

    def get_metrics_summary(self) -> dict:
        """Get a summary of current performance metrics"""
        return {
            'current_delay': self.get_current_delay(),
            'average_delay': self.get_average_delay(),
            'processing_rate': self.get_processing_rate(),
            'queue_size': self.get_queue_size(),
            'backlog_seconds': self.metrics_history[-1].backlog if self.metrics_history else 0.0,
            'real_time_factor': self.get_real_time_factor(),
            'performance_score': self.get_performance_score(),
            'delay_score': self.get_delay_score(),
            'processing_time_score': self.get_processing_time_score(),
            'average_processing_time': self.get_average_processing_time(),
            'total_chunks_processed': len(self.metrics_history),
            'timestamp': datetime.now().isoformat()
        }

    def reset(self):
        """Reset all metrics"""
        self.metrics_history.clear()
        self.chunk_audio_ends.clear()
        self.processing_start_time = None
