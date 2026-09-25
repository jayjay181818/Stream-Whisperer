"""
ExportManager: Handles export functionality for transcript data.
Supports multiple formats: TXT, SRT, JSON, CSV with real-time and batch export.
"""

import os
import json
import csv
from datetime import datetime, timedelta
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QFileDialog, QMessageBox


class ExportManager(QObject):
    """
    Manages export operations for transcription data.
    Supports multiple file formats and both real-time and batch export modes.
    """
    
    # Signals for export operations
    export_started = Signal()
    export_progress = Signal(int)  # progress percentage
    export_completed = Signal(str)  # file path
    export_error = Signal(str)  # error message
    
    # Supported export formats
    EXPORT_FORMATS = {
        'txt': {
            'extension': '.txt',
            'name': 'Plain Text',
            'description': 'Simple text format with timestamps'
        },
        'srt': {
            'extension': '.srt', 
            'name': 'SubRip Subtitle',
            'description': 'Standard subtitle format'
        },
        'json': {
            'extension': '.json',
            'name': 'JSON',
            'description': 'Structured data format'
        },
        'jsonl': {
            'extension': '.jsonl',
            'name': 'JSON Lines',
            'description': 'JSON Lines format - efficient for real-time logging'
        },
        'csv': {
            'extension': '.csv',
            'name': 'CSV Spreadsheet',
            'description': 'Comma-separated values'
        }
    }
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self.real_time_file = None
        self.real_time_format = None
        
    def get_available_formats(self):
        """Get list of available export formats for UI"""
        return [f"{info['name']} ({fmt.upper()})" for fmt, info in self.EXPORT_FORMATS.items()]
    
    def parse_format_selection(self, selection_text):
        """Parse format selection from UI text"""
        for fmt, info in self.EXPORT_FORMATS.items():
            if f"{info['name']} ({fmt.upper()})" == selection_text:
                return fmt
        return 'txt'  # Default fallback
    
    def export_transcript(self, transcript_data, format_type='txt', file_path=None):
        """
        Export transcript data to specified format.
        
        Args:
            transcript_data: List of dict with 'timestamp', 'language', 'text' keys
            format_type: Export format ('txt', 'srt', 'json', 'csv')
            file_path: Output file path (if None, will prompt user)
        """
        try:
            self.export_started.emit()
            
            if not transcript_data:
                raise ValueError("No transcript data to export")
                
            # Get file path if not provided
            if file_path is None:
                file_path = self._get_export_file_path(format_type)
                if not file_path:
                    return False  # User cancelled
                    
            self.export_progress.emit(20)
            
            # Export based on format
            if format_type == 'txt':
                self._export_txt(transcript_data, file_path)
            elif format_type == 'srt':
                self._export_srt(transcript_data, file_path)
            elif format_type == 'json':
                self._export_json(transcript_data, file_path)
            elif format_type == 'jsonl':
                self._export_jsonl(transcript_data, file_path)
            elif format_type == 'csv':
                self._export_csv(transcript_data, file_path)
            else:
                raise ValueError(f"Unsupported format: {format_type}")
                
            self.export_progress.emit(100)
            self.export_completed.emit(file_path)
            return True
            
        except Exception as e:
            self.export_error.emit(str(e))
            return False
    
    def start_real_time_export(self, format_type='jsonl', file_path=None):
        """
        Start real-time export mode where transcripts are appended as they arrive.
        """
        try:
            if file_path is None:
                file_path = self._get_export_file_path(format_type)
                if not file_path:
                    return False
                    
            self.real_time_file = file_path
            self.real_time_format = format_type
            
            # Initialize file with headers if needed
            if format_type == 'csv':
                with open(file_path, 'w', newline='', encoding='utf-8') as f:
                    writer = csv.writer(f)
                    writer.writerow(['Timestamp', 'Language', 'Text'])
            elif format_type == 'json':
                with open(file_path, 'w', encoding='utf-8') as f:
                    json.dump([], f)  # Start with empty array
            elif format_type == 'jsonl':
                # For JSONL, we just create an empty file - no initialization needed
                with open(file_path, 'w', encoding='utf-8') as f:
                    pass  # Empty file ready for appending
                    
            return True
            
        except Exception as e:
            self.export_error.emit(f"Failed to start real-time export: {str(e)}")
            return False
    
    def append_to_real_time_export(self, transcript_entry):
        """
        Append a single transcript entry to real-time export file.
        
        Args:
            transcript_entry: Dict with 'timestamp', 'language', 'text' keys
        """
        if not self.real_time_file or not self.real_time_format:
            return False
            
        try:
            if self.real_time_format == 'txt':
                self._append_txt_entry(transcript_entry, self.real_time_file)
            elif self.real_time_format == 'csv':
                self._append_csv_entry(transcript_entry, self.real_time_file)
            elif self.real_time_format == 'json':
                self._append_json_entry(transcript_entry, self.real_time_file)
            elif self.real_time_format == 'jsonl':
                self._append_jsonl_entry(transcript_entry, self.real_time_file)
            # SRT not suitable for real-time append due to numbering
                
            return True
            
        except Exception as e:
            self.export_error.emit(f"Failed to append to real-time export: {str(e)}")
            return False
    
    def stop_real_time_export(self):
        """Stop real-time export mode"""
        self.real_time_file = None
        self.real_time_format = None
    
    def _get_export_file_path(self, format_type):
        """Get file path from user via file dialog"""
        format_info = self.EXPORT_FORMATS.get(format_type, {'extension': '.txt', 'name': 'Text'})
        
        default_name = f"transcript_{datetime.now().strftime('%Y%m%d_%H%M%S')}{format_info['extension']}"
        
        file_path, _ = QFileDialog.getSaveFileName(
            None,
            f"Export {format_info['name']}",
            default_name,
            f"{format_info['name']} (*{format_info['extension']})"
        )
        
        return file_path if file_path else None
    
    def _export_txt(self, transcript_data, file_path):
        """Export to plain text format"""
        with open(file_path, 'w', encoding='utf-8') as f:
            f.write(f"Transcript Export - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
            f.write("=" * 60 + "\n\n")
            
            for entry in transcript_data:
                timestamp = entry.get('timestamp', '')
                language = entry.get('language', '')
                text = entry.get('text', '').strip()
                
                if text:
                    lang_tag = f" ({language})" if language else ""
                    f.write(f"[{timestamp}]{lang_tag} {text}\n")
    
    @staticmethod
    def _timestamp_to_seconds(timestamp):
        """Parse HH:MM:SS or MM:SS timestamps to seconds."""
        parts = [int(part) for part in str(timestamp).split(':')]
        if len(parts) == 3:
            hours, minutes, seconds = parts
        elif len(parts) == 2:
            hours = 0
            minutes, seconds = parts
        else:
            raise ValueError(f"Invalid timestamp: {timestamp}")
        return hours * 3600 + minutes * 60 + seconds

    @staticmethod
    def _format_srt_timestamp(total_seconds):
        """Format seconds as a valid SubRip timestamp."""
        total_seconds = max(0, int(total_seconds))
        hours = total_seconds // 3600
        minutes = (total_seconds % 3600) // 60
        seconds = total_seconds % 60
        return f"{hours:02d}:{minutes:02d}:{seconds:02d},000"

    def _export_srt(self, transcript_data, file_path):
        """Export to SubRip subtitle format"""
        with open(file_path, 'w', encoding='utf-8') as f:
            subtitle_number = 1
            
            for i, entry in enumerate(transcript_data):
                text = entry.get('text', '').strip()
                if not text:
                    continue
                    
                timestamp = entry.get('timestamp', '00:00:00')
                
                # Calculate start and end times (approximate)
                try:
                    start_seconds = self._timestamp_to_seconds(timestamp)
                    
                    # End time is start + 3 seconds or next entry timestamp
                    if i + 1 < len(transcript_data):
                        next_timestamp = transcript_data[i + 1].get('timestamp', timestamp)
                        end_seconds = self._timestamp_to_seconds(next_timestamp)
                        if end_seconds <= start_seconds:
                            end_seconds = start_seconds + 3
                    else:
                        end_seconds = start_seconds + 3
                    start_time = self._format_srt_timestamp(start_seconds)
                    end_time = self._format_srt_timestamp(end_seconds)
                        
                except (TypeError, ValueError):
                    start_time = "00:00:00,000"
                    end_time = "00:00:03,000"
                
                f.write(f"{subtitle_number}\n")
                f.write(f"{start_time} --> {end_time}\n")
                f.write(f"{text}\n\n")
                
                subtitle_number += 1
    
    def _export_json(self, transcript_data, file_path):
        """Export to JSON format"""
        export_data = {
            'metadata': {
                'export_time': datetime.now().isoformat(),
                'total_entries': len(transcript_data),
                'format_version': '1.0'
            },
            'transcript': transcript_data
        }
        
        with open(file_path, 'w', encoding='utf-8') as f:
            json.dump(export_data, f, indent=2, ensure_ascii=False)
    
    def _export_jsonl(self, transcript_data, file_path):
        """Export to JSON Lines format - each line is a separate JSON object"""
        with open(file_path, 'w', encoding='utf-8') as f:
            for entry in transcript_data:
                # Add metadata to each entry for JSONL format
                jsonl_entry = {
                    'timestamp': entry.get('timestamp', ''),
                    'language': entry.get('language', ''),
                    'text': entry.get('text', '').strip(),
                    'export_time': datetime.now().isoformat()
                }
                # Write each entry as a single line JSON object
                f.write(json.dumps(jsonl_entry, ensure_ascii=False) + '\n')
    
    def _export_csv(self, transcript_data, file_path):
        """Export to CSV format"""
        with open(file_path, 'w', newline='', encoding='utf-8') as f:
            writer = csv.writer(f)
            
            # Write header
            writer.writerow(['Timestamp', 'Language', 'Text'])
            
            # Write data
            for entry in transcript_data:
                writer.writerow([
                    entry.get('timestamp', ''),
                    entry.get('language', ''),
                    entry.get('text', '').strip()
                ])
    
    def _append_txt_entry(self, entry, file_path):
        """Append single entry to text file"""
        with open(file_path, 'a', encoding='utf-8') as f:
            timestamp = entry.get('timestamp', '')
            language = entry.get('language', '')
            text = entry.get('text', '').strip()
            
            if text:
                lang_tag = f" ({language})" if language else ""
                f.write(f"[{timestamp}]{lang_tag} {text}\n")
    
    def _append_csv_entry(self, entry, file_path):
        """Append single entry to CSV file"""
        with open(file_path, 'a', newline='', encoding='utf-8') as f:
            writer = csv.writer(f)
            writer.writerow([
                entry.get('timestamp', ''),
                entry.get('language', ''),
                entry.get('text', '').strip()
            ])
    
    def _append_json_entry(self, entry, file_path):
        """Append single entry to JSON file (reload and rewrite - not ideal for large files)"""
        if not os.path.exists(file_path) or os.path.getsize(file_path) == 0:
            data = []
        else:
            with open(file_path, 'r', encoding='utf-8') as f:
                try:
                    data = json.load(f)
                except json.JSONDecodeError as e:
                    raise ValueError(
                        f"Existing JSON export is invalid; refusing to overwrite prior entries: {file_path}"
                    ) from e

        if isinstance(data, list):
            data.append(entry)
        elif isinstance(data, dict) and 'transcript' in data:
            data['transcript'].append(entry)
            data.setdefault('metadata', {})['total_entries'] = len(data['transcript'])
        else:
            raise ValueError(f"Unsupported JSON export structure in {file_path}")

        temp_path = f"{file_path}.tmp"
        with open(temp_path, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        os.replace(temp_path, file_path)
    
    def _append_jsonl_entry(self, entry, file_path):
        """Append single entry to JSON Lines file (efficient - just append one line)"""
        jsonl_entry = {
            'timestamp': entry.get('timestamp', ''),
            'language': entry.get('language', ''),
            'text': entry.get('text', '').strip(),
            'export_time': datetime.now().isoformat()
        }
        
        # Append creates the file when it does not exist.
        with open(file_path, 'a', encoding='utf-8') as f:
            f.write(json.dumps(jsonl_entry, ensure_ascii=False) + '\n')
