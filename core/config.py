"""
Configuration management for Stream Whisperer using dataclasses.
Provides type safety, validation, and documentation for all configuration options.
"""

from dataclasses import dataclass, field
from typing import Optional, Dict, Any
from core.states import ReconnectionStrategy
from core.utils import get_optimal_compute_type, torch_cuda_available


@dataclass
class ModelConfig:
    """Configuration for Whisper model settings"""
    name: str = "small"
    task: str = "translate"  # 'transcribe' or 'translate'
    language: Optional[str] = None  # Auto-detect if None
    beam_size: int = 5
    best_of: int = 5
    temperature: float = 0.0
    
    def __post_init__(self):
        """Validate configuration after initialization"""
        valid_models = ['tiny', 'tiny.en', 'small', 'small.en', 'medium', 'medium.en', 'large', 'large-v3']
        if self.name not in valid_models:
            raise ValueError(f"Model must be one of {valid_models}, got {self.name}")
        
        if self.task not in ['transcribe', 'translate']:
            raise ValueError(f"Task must be 'transcribe' or 'translate', got {self.task}")
        
        if self.beam_size < 0:
            raise ValueError("beam_size must be non-negative")


@dataclass 
class FasterWhisperConfig:
    """Configuration for faster-whisper implementation"""
    enabled: bool = False
    model_path: str = "whisper-large-v2-ct2/"
    device: str = "auto"  # 'cuda', 'cpu', or 'auto'
    compute_type: str = field(default_factory=get_optimal_compute_type)
    
    def __post_init__(self):
        """Auto-detect device if set to 'auto'"""
        if self.device == "auto":
            try:
                import torch
                self.device = "cuda" if torch_cuda_available(torch) else "cpu"
            except ImportError:
                self.device = "cpu"


@dataclass
class AudioConfig:
    """Audio processing configuration"""
    interval: int = 5  # Seconds between model calls
    history_buffer_size: int = 0  # Seconds of context for conditioning
    preferred_quality: str = "audio_only"
    use_vad: bool = True  # Voice Activity Detection
    direct_url: bool = False  # Skip streamlink processing
    
    def __post_init__(self):
        """Validate audio configuration"""
        if self.interval <= 0:
            raise ValueError("interval must be positive")
        
        if self.history_buffer_size < 0:
            raise ValueError("history_buffer_size must be non-negative")


@dataclass
class ReconnectionConfig:
    """Auto-reconnection configuration"""
    enabled: bool = True
    max_attempts: int = 5
    base_delay: int = 10  # seconds
    strategy: ReconnectionStrategy = ReconnectionStrategy.EXPONENTIAL_BACKOFF
    
    def __post_init__(self):
        """Validate reconnection configuration"""
        if self.max_attempts < 0:
            raise ValueError("max_attempts must be non-negative")
        
        if self.base_delay <= 0:
            raise ValueError("base_delay must be positive")


@dataclass
class AutoSaveConfig:
    """Automatic transcript and log saving configuration"""
    # Transcript auto-saving
    save_transcripts: bool = False
    transcript_folder: str = "./transcripts"
    transcript_format: str = "txt"  # txt, srt, json, csv
    
    # Log file management  
    save_logs: bool = False
    log_folder: str = "./logs"
    log_level: str = "INFO"  # DEBUG, INFO, WARNING, ERROR
    
    def __post_init__(self):
        """Validate auto-save configuration"""
        from pathlib import Path
        
        valid_formats = ["txt", "srt", "json", "csv"]
        if self.transcript_format not in valid_formats:
            raise ValueError(f"transcript_format must be one of {valid_formats}")
        
        valid_log_levels = ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
        if self.log_level not in valid_log_levels:
            raise ValueError(f"log_level must be one of {valid_log_levels}")
        
        # Validate and normalize paths
        if self.save_transcripts:
            try:
                transcript_path = Path(self.transcript_folder).expanduser().resolve()
                self.transcript_folder = str(transcript_path)
            except Exception as e:
                raise ValueError(f"Invalid transcript folder path: {e}")
        
        if self.save_logs:
            try:
                log_path = Path(self.log_folder).expanduser().resolve()  
                self.log_folder = str(log_path)
            except Exception as e:
                raise ValueError(f"Invalid log folder path: {e}")


@dataclass
class ProxyConfig:
    """Proxy configuration for GUI"""
    enabled: bool = False
    proxy_type: str = "HTTP"  # HTTP, HTTPS, SOCKS4, SOCKS5
    host: str = ""
    port: int = 8080
    username: Optional[str] = None
    password: Optional[str] = None
    
    def __post_init__(self):
        """Validate proxy configuration"""
        valid_types = ["HTTP", "HTTPS", "SOCKS4", "SOCKS5"]
        if self.proxy_type not in valid_types:
            raise ValueError(f"proxy_type must be one of {valid_types}")
        
        if self.enabled and not self.host:
            raise ValueError("host is required when proxy is enabled")
        
        if self.port <= 0 or self.port > 65535:
            raise ValueError("port must be between 1 and 65535")


@dataclass
class StreamConfig:
    """Main configuration class combining all settings"""
    url: str = ""
    model: ModelConfig = field(default_factory=ModelConfig)
    faster_whisper: FasterWhisperConfig = field(default_factory=FasterWhisperConfig)
    audio: AudioConfig = field(default_factory=AudioConfig)
    reconnection: ReconnectionConfig = field(default_factory=ReconnectionConfig)
    auto_save: AutoSaveConfig = field(default_factory=AutoSaveConfig)
    proxy: ProxyConfig = field(default_factory=ProxyConfig)
    
    # Additional GUI-specific settings
    twitch_token: Optional[str] = None
    export_format: str = "txt"
    
    def __post_init__(self):
        """Validate stream configuration"""
        if not self.url and hasattr(self, '_require_url'):
            raise ValueError("URL is required for stream processing")
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert configuration to dictionary for legacy compatibility"""
        return {
            'url': self.url,
            'model': self.model.name,
            'task': self.model.task,
            'language': self.model.language,
            'beam_size': self.model.beam_size,
            'best_of': self.model.best_of,
            'temperature': self.model.temperature,
            'use_faster_whisper': self.faster_whisper.enabled,
            'faster_whisper_model_path': self.faster_whisper.model_path,
            'faster_whisper_device': self.faster_whisper.device,
            'faster_whisper_compute_type': self.faster_whisper.compute_type,
            'interval': self.audio.interval,
            'history_buffer_size': self.audio.history_buffer_size,
            'preferred_quality': self.audio.preferred_quality,
            'use_vad': self.audio.use_vad,
            'direct_url': self.audio.direct_url,
            'auto_reconnect_enabled': self.reconnection.enabled,
            'max_reconnect_attempts': self.reconnection.max_attempts,
            'reconnect_delay': self.reconnection.base_delay,
            'exponential_backoff': self.reconnection.strategy == ReconnectionStrategy.EXPONENTIAL_BACKOFF,
        }
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'StreamConfig':
        """Create configuration from dictionary for legacy compatibility"""
        config = cls()
        
        # Update basic fields
        config.url = data.get('url', '')
        config.twitch_token = data.get('twitch_token')
        config.export_format = data.get('export_format', 'txt')
        
        # Update model config
        config.model.name = data.get('model', 'small')
        config.model.task = data.get('task', 'translate')
        config.model.language = data.get('language')
        config.model.beam_size = data.get('beam_size', 5)
        config.model.best_of = data.get('best_of', 5)
        config.model.temperature = data.get('temperature', 0.0)
        
        # Update faster-whisper config
        config.faster_whisper.enabled = data.get('use_faster_whisper', False)
        config.faster_whisper.model_path = data.get('faster_whisper_model_path', 'whisper-large-v2-ct2/')
        config.faster_whisper.device = data.get('faster_whisper_device', 'auto')
        config.faster_whisper.compute_type = data.get('faster_whisper_compute_type', get_optimal_compute_type())
        
        # Update audio config
        config.audio.interval = data.get('interval', 5)
        config.audio.history_buffer_size = data.get('history_buffer_size', 0)
        config.audio.preferred_quality = data.get('preferred_quality', 'audio_only')
        config.audio.use_vad = data.get('use_vad', True)
        config.audio.direct_url = data.get('direct_url', False)
        
        # Update reconnection config
        config.reconnection.enabled = data.get('auto_reconnect_enabled', True)
        config.reconnection.max_attempts = data.get('max_reconnect_attempts', 5)
        config.reconnection.base_delay = data.get('reconnect_delay', 10)
        exponential_backoff = data.get('exponential_backoff', True)
        config.reconnection.strategy = (ReconnectionStrategy.EXPONENTIAL_BACKOFF 
                                      if exponential_backoff 
                                      else ReconnectionStrategy.LINEAR_BACKOFF)
        
        return config
    
    def validate(self):
        """Validate the complete configuration"""
        # Trigger all __post_init__ validations
        self.__post_init__()
        self.model.__post_init__()
        self.faster_whisper.__post_init__()
        self.audio.__post_init__()
        self.reconnection.__post_init__()
        self.auto_save.__post_init__()
        self.proxy.__post_init__()
        
        # Additional cross-field validations
        if self.model.name.endswith('.en') and self.model.language and self.model.language not in ['en', 'English']:
            raise ValueError("English-only models cannot be used with non-English language setting")


# Convenience function for creating default configurations
def create_default_config() -> StreamConfig:
    """Create a StreamConfig with sensible defaults"""
    return StreamConfig()
