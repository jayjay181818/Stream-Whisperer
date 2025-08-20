"""
Performance monitoring for Stream Whisperer.
Tracks transcription delay and provides metrics for performance visualization.
"""

import time
from collections import deque
from dataclasses import dataclass
from typing import Optional, List
from datetime import datetime


@dataclass
class PerformanceMetrics:
    """Performance metrics data class"""
    timestamp: float
    processing_time: float  # Time taken to process a chunk
    delay: float  # How far behind real-time processing is
    queue_size: int  # Number of items waiting to be processed
    audio_chunk_size: int  # Size of the audio chunk processed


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
        self.audio_buffer: List[float] = []  # Track audio buffer timestamps
        
    def start_processing(self):
        """Mark the start of a processing cycle"""
        self.processing_start_time = time.time()
        
    def end_processing(self, audio_chunk_size: int = 0):
        """
        Mark the end of a processing cycle and record metrics.
        
        Args:
            audio_chunk_size: Size of the audio chunk that was processed
        """
        if self.processing_start_time is None:
            return
            
        processing_time = time.time() - self.processing_start_time
        current_time = time.time()
        
        # Calculate delay based on how much real-time we've fallen behind
        expected_time = self.target_interval
        delay = max(0, processing_time - expected_time)
        
        # Estimate queue size based on accumulated delay
        queue_size = int(delay / expected_time)
        
        # Create metrics object
        metrics = PerformanceMetrics(
            timestamp=current_time,
            processing_time=processing_time,
            delay=delay,
            queue_size=queue_size,
            audio_chunk_size=audio_chunk_size
        )
        
        # Add to history
        self.metrics_history.append(metrics)
        
        # Reset for next cycle
        self.processing_start_time = None
        
    def add_audio_timestamp(self, timestamp: float):
        """
        Add an audio chunk timestamp to track buffer.
        
        Args:
            timestamp: Timestamp when audio chunk was captured
        """
        self.audio_buffer.append(timestamp)
        # Keep only recent timestamps (last 60 seconds worth)
        current_time = time.time()
        self.audio_buffer = [t for t in self.audio_buffer if current_time - t < 60]
        
    def get_current_delay(self) -> float:
        """Get current estimated delay in seconds"""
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
        """Get current estimated queue size"""
        if not self.metrics_history:
            return 0
        return self.metrics_history[-1].queue_size
        
    def get_performance_score(self) -> int:
        """
        Get a performance score from 0-100 (100 is best performance).
        Takes into account delay, processing time, and queue size.
        """
        if not self.metrics_history:
            return 100
            
        avg_delay = self.get_average_delay()
        avg_processing_time = sum(m.processing_time for m in self.metrics_history) / len(self.metrics_history)
        
        # Calculate score based on how close we are to real-time processing
        # Lower delay and processing time = higher score
        delay_score = max(0, 100 - (avg_delay * 10))  # 10 points per second of delay
        processing_score = max(0, 100 - (avg_processing_time * 5))  # 5 points per second of processing time
        
        # Combine scores (weighted average)
        score = (delay_score * 0.7) + (processing_score * 0.3)
        
        return int(max(0, min(100, score)))
        
    def get_delay_score(self) -> int:
        """
        Get a delay score from 0-100 (100 is best).
        Based solely on current delay.
        """
        if not self.metrics_history:
            return 100
            
        current_delay = self.get_current_delay()
        # 100 points per second of delay
        delay_score = max(0, 100 - (current_delay * 100))
        return int(max(0, min(100, delay_score)))
        
    def get_processing_time_score(self) -> int:
        """
        Get a processing time score from 0-100 (100 is best).
        Based solely on average processing time.
        """
        if not self.metrics_history:
            return 100
            
        avg_processing_time = sum(m.processing_time for m in self.metrics_history) / len(self.metrics_history)
        # 20 points per second of processing time
        processing_score = max(0, 100 - (avg_processing_time * 20))
        return int(max(0, min(100, processing_score)))
        
    def get_average_processing_time(self) -> float:
        """
        Get average processing time in seconds.
        """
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
        self.processing_start_time = None
        self.audio_buffer.clear()