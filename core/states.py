"""
State management enums and classes for Stream Whisperer.
Provides clear state definitions for connection and processing states.
"""

from enum import Enum, auto


class ConnectionState(Enum):
    """
    Audio connection states for clear state management.
    Used by AudioWorker to track connection lifecycle.
    """
    DISCONNECTED = "disconnected"
    CONNECTING = "connecting" 
    CONNECTED = "connected"
    RECONNECTING = "reconnecting"
    FAILED = "failed"
    STOPPING = "stopping"


class ProcessingState(Enum):
    """
    Audio processing states for the transcription pipeline.
    """
    IDLE = auto()
    LOADING_MODEL = auto()
    PROCESSING_AUDIO = auto()
    TRANSCRIBING = auto()
    STOPPING = auto()
    ERROR = auto()


class ReconnectionStrategy(Enum):
    """
    Strategies for handling connection failures and reconnection attempts.
    """
    IMMEDIATE = "immediate"          # Reconnect immediately
    LINEAR_BACKOFF = "linear"        # Linear delay increase
    EXPONENTIAL_BACKOFF = "exponential"  # Exponential delay increase
    DISABLED = "disabled"            # No automatic reconnection