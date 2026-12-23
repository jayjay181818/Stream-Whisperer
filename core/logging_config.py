"""
Centralized logging configuration for Stream Whisperer.
Provides structured logging with appropriate levels and formatters.
"""

import logging
from datetime import datetime
import sys
from pathlib import Path


def setup_logging(level=logging.INFO, log_file=None, console_output=True, auto_save_config=None):
    """
    Configure logging for the application.
    
    Args:
        level: Logging level (DEBUG, INFO, WARNING, ERROR, CRITICAL)
        log_file: Optional path to log file
        console_output: Whether to output to console
        auto_save_config: Optional AutoSaveConfig for automatic log file management
    
    Returns:
        tuple: (logging.Logger, str or None) - Configured root logger and log file path
    """
    # Setup auto-save log file if configured
    if auto_save_config is not None and auto_save_config.save_logs:
        try:
            from .auto_save import setup_session_logging
            auto_log_file = setup_session_logging(auto_save_config)
            if auto_log_file and not log_file:
                log_file = auto_log_file
        except ImportError:
            pass  # auto_save module not available
    
    # Create formatter
    formatter = logging.Formatter(
        '%(asctime)s - %(name)s - %(levelname)s - %(message)s',
        datefmt='%H:%M:%S'
    )
    
    # Get root logger
    root_logger = logging.getLogger()
    root_logger.setLevel(level)
    
    # Only replace handlers owned by this app. Other handlers may belong to an embedding client.
    close_session_logging()
    
    # Add console handler if requested
    if console_output:
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setFormatter(formatter)
        console_handler.setLevel(level)
        console_handler.stream_whisperer = True
        root_logger.addHandler(console_handler)
    
    # Add file handler if log_file specified
    if log_file:
        file_path = Path(log_file)
        file_path.parent.mkdir(parents=True, exist_ok=True)
        
        file_handler = logging.FileHandler(file_path, encoding='utf-8')
        file_handler.setFormatter(formatter)
        file_handler.setLevel(level)
        file_handler.stream_whisperer = True
        root_logger.addHandler(file_handler)
        
        # Log initialization message
        logger = get_logger(__name__)
        logger.info(f"🗂️  Log file initialized: {log_file}")
    
    return root_logger, log_file


def close_session_logging():
    root = logging.getLogger()
    for handler in root.handlers[:]:
        if getattr(handler, "stream_whisperer", False):
            root.removeHandler(handler)
            handler.close()


class SessionLog:
    """Worker-local event log. Only pass known events, never captions, URLs or credentials."""

    def __init__(self, config):
        from .auto_save import setup_session_logging
        self.level = logging.getLevelName(config.log_level)
        self.handle = open(setup_session_logging(config), "x", encoding="utf-8")

    def write(self, level, event):
        if level >= self.level:
            self.handle.write(f"{datetime.now():%H:%M:%S} - {logging.getLevelName(level)} - {event}\n")
            self.handle.flush()

    def close(self):
        self.handle.close()


def get_logger(name):
    """
    Get a logger with the specified name.
    
    Args:
        name: Logger name (usually __name__)
    
    Returns:
        logging.Logger: Logger instance
    """
    return logging.getLogger(name)


class TranscriptLogger:
    """
    Special logger for transcript output that maintains the clean format
    while providing structured logging for other messages.
    """
    
    def __init__(self, name="transcript"):
        self.logger = get_logger(name)
        self._setup_transcript_handler()
    
    def _setup_transcript_handler(self):
        """Setup a special handler for transcript output"""
        # Create a simple formatter for transcripts
        transcript_formatter = logging.Formatter('%(message)s')
        
        # Create handler that outputs to stdout
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(transcript_formatter)
        handler.setLevel(logging.INFO)
        
        # Create a separate logger for transcripts
        transcript_logger = logging.getLogger("transcript_output")
        transcript_logger.setLevel(logging.INFO)
        transcript_logger.propagate = False  # Don't propagate to root logger
        transcript_logger.handlers.clear()
        transcript_logger.addHandler(handler)
        
        self._transcript_logger = transcript_logger
    
    def log_transcript(self, timestamp, language, text):
        """
        Log transcript in the original format.
        
        Args:
            timestamp: Formatted timestamp string
            language: Language indicator (can be empty)
            text: Transcribed text
        """
        formatted_message = f"{timestamp} {language} {text}".strip()
        self._transcript_logger.info(formatted_message)
    
    def log_status(self, message, level=logging.INFO):
        """
        Log status messages using the regular logger.
        
        Args:
            message: Status message
            level: Logging level
        """
        self.logger.log(level, message)