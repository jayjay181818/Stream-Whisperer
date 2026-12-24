"""
Automatic transcript and log saving functionality for Stream Whisperer.
Handles file rotation, naming schemes, and directory management.
"""

import csv
import json
from uuid import uuid4
from pathlib import Path
from datetime import datetime
from typing import Optional, List
from dataclasses import dataclass

from .config import AutoSaveConfig
from .logging_config import get_logger
from .transcript_io import CSV_ENCODING, atomic_text, write_srt

logger = get_logger(__name__)


@dataclass
class TranscriptEntry:
    """Individual transcript entry with metadata"""
    timestamp: str
    text: str
    language: str = ""
    confidence: float = -1.0
    original_text: str = ""
    translated_text: str = ""
    start_seconds: float | None = None
    end_seconds: float | None = None


class AutoSaveManager:
    """Manages automatic saving of transcripts and log files"""
    
    def __init__(self, config: AutoSaveConfig):
        self.config = config
        self.current_session_id = self._generate_session_id()
        self.transcript_entries: List[TranscriptEntry] = []
        self._saved_count = 0
        
        # Create the transcript folder on write, so a temporarily unavailable
        # destination cannot prevent us retaining entries and retrying later.
        if self.config.save_logs:
            self._ensure_directory_exists(self.config.log_folder)
    
    def _generate_session_id(self) -> str:
        """Generate unique session identifier with timestamp"""
        now = datetime.now()
        return f"{now:%Y%m%d_%H%M%S}_{now.microsecond // 1000:03d}_{uuid4().hex[:8]}"
    
    def _ensure_directory_exists(self, folder_path: str) -> None:
        """Create directory if it doesn't exist"""
        try:
            # Convert relative paths to absolute paths
            abs_path = Path(folder_path).resolve()
            abs_path.mkdir(parents=True, exist_ok=True)
            logger.debug(f"Ensured directory exists: {abs_path}")
        except OSError as e:
            # More specific error handling for permission/path issues
            logger.error(f"Failed to create directory {folder_path}: {e}")
            raise OSError(f"Cannot create directory '{folder_path}': {e}") from e
        except Exception as e:
            logger.error(f"Unexpected error creating directory {folder_path}: {e}")
            raise
    
    def add_transcript_entry(self, text: str, timestamp: str, language: str = "", confidence: float = -1.0,
                             *, original_text="", translated_text="", start_seconds=None, end_seconds=None):
        """Keep unsaved entries in memory and propagate failures to the GUI or CLI."""
        if not self.config.save_transcripts or not text.strip():
            return
        self.transcript_entries.append(TranscriptEntry(
            timestamp=timestamp, text=text.strip(), language=language, confidence=confidence,
            original_text=original_text, translated_text=translated_text,
            start_seconds=start_seconds, end_seconds=end_seconds,
        ))
        self._save_transcript_file()

    @property
    def transcript_path(self):
        name = f"transcript_{self.current_session_id}.{self.config.transcript_format}"
        return Path(self.config.transcript_folder) / name

    def _save_transcript_file(self):
        if not self.transcript_entries:
            return
        fmt = self.config.transcript_format
        if not self.transcript_path.parent.is_dir():
            self._ensure_directory_exists(self.config.transcript_folder)
        encoding = CSV_ENCODING if fmt == "csv" else "utf-8"
        with atomic_text(self.transcript_path, encoding) as handle:
            if fmt == "txt":
                handle.write("# Stream Whisperer Transcript\n")
                handle.write(f"# Session: {self.current_session_id}\n")
                handle.write(f"# Generated: {datetime.now().isoformat()}\n\n")
                for entry in self.transcript_entries:
                    handle.write(f"[{entry.timestamp}] {entry.text}\n")
            elif fmt == "srt":
                write_srt(handle, [vars(entry) for entry in self.transcript_entries])
            elif fmt == "json":
                handle.write(json.dumps({
                    "session_id": self.current_session_id,
                    "generated": datetime.now().isoformat(),
                    "entries": [vars(entry) for entry in self.transcript_entries],
                }, ensure_ascii=False))
            elif fmt == "csv":
                writer = csv.DictWriter(handle, fieldnames=list(TranscriptEntry.__annotations__))
                writer.writeheader()
                writer.writerows(vars(entry) for entry in self.transcript_entries)
            else:
                raise ValueError(f"Unsupported transcript format: {fmt}")
        self._saved_count = len(self.transcript_entries)

    def start_new_session(self):
        if self.transcript_entries:
            self.finalize_session()
        self.current_session_id = self._generate_session_id()
        self.transcript_entries = []
        self._saved_count = 0
        logger.info("Started new transcript session: %s", self.current_session_id)

    def get_log_file_path(self) -> Optional[str]:
        """Get the path for the current log file"""
        if not self.config.save_logs:
            return None
            
        filename = f"stream_whisperer_{self.current_session_id}.log"
        filepath = Path(self.config.log_folder) / filename
        
        return str(filepath)
    
    def finalize_session(self) -> Optional[str]:
        """Retry pending writes without unnecessarily replacing a complete file."""
        if not self.config.save_transcripts or not self.transcript_entries:
            return None
        if self._saved_count != len(self.transcript_entries) or not self.transcript_path.is_file():
            self._save_transcript_file()
        logger.info("Finalized transcript session: %s", self.transcript_path)
        return str(self.transcript_path)


# Convenience functions for easy integration
def create_auto_save_manager(config: AutoSaveConfig) -> AutoSaveManager:
    """Create and configure an AutoSaveManager"""
    return AutoSaveManager(config)


def setup_session_logging(config: AutoSaveConfig) -> Optional[str]:
    """Setup session-based logging and return log file path"""
    if not config.save_logs:
        return None
        
    manager = AutoSaveManager(config)
    return manager.get_log_file_path()