# Stream Whisperer - Project Context for Qwen Code

## Project Overview

Stream Whisperer is a Python application that provides real-time transcription and translation of audio from livestreams. It uses Streamlink to extract audio from various streaming platforms and OpenAI's Whisper (or faster-whisper) for AI-powered transcription and translation.

The application features both a command-line interface (CLI) and a modern graphical user interface (GUI) built with PySide6. Key features include dual engine support (OpenAI Whisper and faster-whisper), voice activity detection, language auto-detection, auto-reconnection capabilities, and support for various export formats.

## Project Structure

```
Stream-Whisperer/
├── core/                          # Shared utilities and core functionality
│   ├── __init__.py
│   ├── utils.py                  # Platform utilities and shared functions
│   ├── states.py                 # State management enums
│   ├── logging_config.py         # Centralized logging configuration
│   ├── config.py                 # Type-safe configuration management
│   ├── auto_save.py              # Auto-save functionality for transcripts
│   ├── performance_monitor.py    # Performance monitoring and metrics
│   ├── process_manager.py        # Robust process management and cleanup
│   └── example_usage.py          # Usage examples and documentation
├── gui/                          # GUI components
│   ├── main_window.py            # Main PySide6 interface
│   ├── audio_worker.py           # QThread-based audio processing worker
│   ├── model_manager.py          # Handles model detection and loading
│   ├── export_manager.py         # Multi-format export system
│   └── styles/                   # GUI styling files
├── translator.py                 # Main CLI application
├── gui_translator.py             # GUI application entry point
├── install_gui.py                # Installation script
├── start_gui.py                  # Cross-platform startup script
├── vad.py                        # Voice Activity Detection
├── requirements.txt              # CLI dependencies
├── requirements-gui.txt          # GUI dependencies
└── ...
```

## Key Technologies

- **Python 3.8+**: Primary programming language
- **PySide6**: GUI framework
- **OpenAI Whisper**: Original transcription engine
- **faster-whisper**: High-performance alternative to OpenAI Whisper
- **Streamlink**: Stream URL extraction
- **FFmpeg**: Audio processing
- **PyTorch**: AI model inference
- **Silero VAD**: Voice Activity Detection

## Building and Running

### Prerequisites
1. Python 3.8+
2. FFmpeg
3. CUDA 12.1+ (optional, for GPU acceleration)

### Setup
```bash
# Create virtual environment
python -m venv .venv

# Activate virtual environment
# Windows:
.venv\Scripts\activate
# Linux/Mac:
source .venv/bin/activate

# Install dependencies
python install_gui.py
```

### Running the Application

#### GUI Mode (Recommended)
```bash
# Easy startup with automatic setup
python start_gui.py
```

#### CLI Mode
```bash
# Basic usage
python translator.py twitch.tv/channelname

# With faster-whisper
python translator.py URL --use_faster_whisper

# Direct URL
python translator.py URL --direct_url
```

## Development Conventions

### Code Organization
- Core functionality is placed in the `core/` directory
- GUI components are in the `gui/` directory
- Configuration is managed through dataclasses in `core/config.py`
- State management uses enums defined in `core/states.py`
- Shared utilities are in `core/utils.py`
- Performance monitoring is handled by `core/performance_monitor.py`

### Logging
- Uses structured logging with the `logging` module
- Transcript output is handled by `TranscriptLogger` in `core/logging_config.py`
- Log levels: DEBUG, INFO, WARNING, ERROR

### Configuration
- Type-safe configuration using dataclasses
- Validation with `__post_init__` methods
- Legacy dictionary compatibility via `to_dict()` and `from_dict()`

### GUI Architecture
- Uses QThread-based `AudioWorker` for non-blocking audio processing
- Implements MVC pattern with clear separation of concerns
- Features a detachable transcript window with transparency control
- Includes auto-reconnection capabilities with user-configurable settings
- Performance monitoring with real-time metrics display

### Testing
- Component testing with `test_gui.py`
- Quick functionality testing with `quick_gui_test.py`
- Debugging tools like `debug_device_detection.py`

## Key Features

### Dual Engine Support
- OpenAI Whisper: Original implementation with broad compatibility
- faster-whisper: ~4x faster inference, ~50% less memory usage

### Auto-Reconnection
- Automatic detection of connection failures
- Configurable retry logic with exponential backoff
- Manual override with force reconnection option

### Voice Activity Detection
- Silero VAD for improved accuracy
- Reduces processing load by filtering silent segments

### Export Formats
- TXT: Plain text with timestamps
- SRT: Standard subtitle format
- JSON: Structured data with metadata
- CSV: Spreadsheet-compatible format

### Transparency Overlay
- Detachable window with adjustable transparency
- Always-on-top mode for streaming setups
- Frameless overlay for distraction-free viewing

### Performance Monitoring
- Real-time performance metrics display
- Performance scoring system (0-100%)
- Delay tracking and backlog monitoring
- Processing rate measurement
- Visual performance bar with color coding

## Common Development Tasks

### Adding a New Configuration Option
1. Add the field to the appropriate dataclass in `core/config.py`
2. Implement validation in the `__post_init__` method
3. Update the GUI configuration panels to include the new option
4. Modify the CLI argument parser in `translator.py` if needed

### Implementing a New Export Format
1. Add the format to the `valid_formats` list in `AutoSaveConfig.__post_init__`
2. Implement the export logic in `gui/export_manager.py`
3. Update the GUI export options in `gui/main_window.py`

### Adding a New State
1. Add the state to the appropriate enum in `core/states.py`
2. Update state transition logic in `gui/audio_worker.py`
3. Modify the GUI to handle the new state if necessary

### Adding Performance Metrics
1. Update the `PerformanceMonitor` class in `core/performance_monitor.py`
2. Modify the audio processing loops in `gui/audio_worker.py` and `translator.py`
3. Update the GUI to display new metrics in `gui/main_window.py`

## Troubleshooting

### Installation Issues
- Run `python install_gui.py` first for dependency checking
- Ensure virtual environment is activated
- Check Python version compatibility

### Runtime Issues
- Use `python debug_device_detection.py` to check GPU availability
- For repetition loops, increase beam_size or reduce history_buffer_size
- For performance issues, use faster-whisper or smaller models

### Platform-Specific Issues
- macOS: Automatic MPS fallback and compute type optimization
- Windows: Use `start_gui.bat` instead of shell scripts
- Linux: May require additional ALSA/PulseAudio packages