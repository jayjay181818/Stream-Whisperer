"""
Automatic transcript and log saving functionality for Stream Whisperer.
Handles file rotation, naming schemes, and directory management.
"""

import os
import json
from pathlib import Path
from datetime import datetime, timezone
from typing import Optional, List, Dict, Any
from dataclasses import dataclass

from .config import AutoSaveConfig
from .logging_config import get_logger

logger = get_logger(__name__)


@dataclass
class TranscriptEntry:
    """Individual transcript entry with metadata"""
    timestamp: str
    text: str
    language: str = ""
    confidence: float = 0.0


class AutoSaveManager:
    """Manages automatic saving of transcripts and log files"""
    
    def __init__(self, config: AutoSaveConfig):
        self.config = config
        self.current_session_id = self._generate_session_id()
        self.transcript_entries: List[TranscriptEntry] = []
        
        # Ensure directories exist if auto-save is enabled
        if self.config.save_transcripts:
            self._ensure_directory_exists(self.config.transcript_folder)
            
        if self.config.save_logs:
            self._ensure_directory_exists(self.config.log_folder)
    
    def _generate_session_id(self) -> str:
        """Generate unique session identifier with timestamp"""
        now = datetime.now()
        return f"{now.strftime('%Y%m%d_%H%M%S')}_{now.microsecond // 1000:03d}"
    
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
    
    def add_transcript_entry(self, text: str, timestamp: str, language: str = "", confidence: float = 0.0) -> None:
        """Add transcript entry and save to file if auto-save is enabled"""
        if not self.config.save_transcripts or not text.strip():
            return
            
        entry = TranscriptEntry(
            timestamp=timestamp,
            text=text.strip(),
            language=language,
            confidence=confidence
        )
        
        self.transcript_entries.append(entry)
        
        # Save immediately to ensure no data loss
        try:
            self._save_transcript_file()
        except Exception as e:
            logger.error(f"Failed to save transcript: {e}")
    
    def _save_transcript_file(self) -> None:
        """Save current transcript entries to file"""
        if not self.transcript_entries:
            return
            
        # Generate filename with session ID
        timestamp_str = datetime.now().strftime('%Y%m%d_%H%M%S')
        filename = f"transcript_{self.current_session_id}.{self.config.transcript_format}"
        filepath = Path(self.config.transcript_folder).resolve() / filename
        
        try:
            if self.config.transcript_format == "txt":
                self._save_as_txt(filepath)
            elif self.config.transcript_format == "srt":
                self._save_as_srt(filepath)
            elif self.config.transcript_format == "json":
                self._save_as_json(filepath)
            elif self.config.transcript_format == "csv":
                self._save_as_csv(filepath)
            else:
                logger.warning(f"Unknown transcript format: {self.config.transcript_format}")
                
            logger.debug(f"Saved transcript to: {filepath}")
            
        except Exception as e:
            logger.error(f"Failed to save transcript file {filepath}: {e}")
            raise
    
    def _save_as_txt(self, filepath: Path) -> None:
        """Save transcript as plain text with timestamps"""
        with open(filepath, 'w', encoding='utf-8') as f:
            f.write(f"# Stream Whisperer Transcript\n")
            f.write(f"# Session: {self.current_session_id}\n")
            f.write(f"# Generated: {datetime.now().isoformat()}\n\n")
            
            for entry in self.transcript_entries:
                f.write(f"[{entry.timestamp}] {entry.text}\n")
    
    def _save_as_srt(self, filepath: Path) -> None:
        """Save transcript as SRT subtitle format"""
        with open(filepath, 'w', encoding='utf-8') as f:
            for i, entry in enumerate(self.transcript_entries, 1):
                # Simple time handling - use entry timestamp for both start and end
                # In a real implementation, you'd want actual duration data
                start_time = f"{entry.timestamp}.000"
                end_time = f"{entry.timestamp}.999"  # Placeholder
                
                f.write(f"{i}\n")
                f.write(f"{start_time} --> {end_time}\n")
                f.write(f"{entry.text}\n\n")
    
    def _save_as_json(self, filepath: Path) -> None:
        """Save transcript as structured JSON"""
        data = {
            "session_id": self.current_session_id,
            "generated": datetime.now().isoformat(),
            "entries": [
                {
                    "timestamp": entry.timestamp,
                    "text": entry.text,
                    "language": entry.language,
                    "confidence": entry.confidence
                }
                for entry in self.transcript_entries
            ]
        }
        
        with open(filepath, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
    
    def _save_as_csv(self, filepath: Path) -> None:
        """Save transcript as CSV format"""
        import csv
        
        with open(filepath, 'w', newline='', encoding='utf-8') as f:
            writer = csv.writer(f)
            writer.writerow(['timestamp', 'text', 'language', 'confidence'])
            
            for entry in self.transcript_entries:
                writer.writerow([entry.timestamp, entry.text, entry.language, entry.confidence])
    
    def start_new_session(self) -> None:
        """Start a new transcript session (creates new file)"""
        if self.config.save_transcripts and self.transcript_entries:
            # Save current session before starting new one
            self._save_transcript_file()
        
        # Reset for new session
        self.current_session_id = self._generate_session_id()
        self.transcript_entries = []
        
        logger.info(f"Started new transcript session: {self.current_session_id}")
    
    def get_log_file_path(self) -> Optional[str]:
        """Get the path for the current log file"""
        if not self.config.save_logs:
            return None
            
        timestamp_str = datetime.now().strftime('%Y%m%d_%H%M%S')
        filename = f"stream_whisperer_{timestamp_str}.log"
        filepath = Path(self.config.log_folder) / filename
        
        return str(filepath)
    
    def finalize_session(self) -> Optional[str]:
        """Finalize the current session and return transcript filepath if saved"""
        if not self.config.save_transcripts or not self.transcript_entries:
            return None
            
        try:
            self._save_transcript_file()
            filename = f"transcript_{self.current_session_id}.{self.config.transcript_format}"
            filepath = Path(self.config.transcript_folder) / filename
            logger.info(f"Finalized transcript session: {filepath}")
            return str(filepath)
        except Exception as e:
            logger.error(f"Failed to finalize transcript session: {e}")
            return None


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