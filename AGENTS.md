# AGENTS.md

This file provides guidance to Codex (Codex.ai/code) when working with code in this repository.

## Project Overview

This is a Python command-line utility for real-time transcription and translation of audio from livestreams. It combines streamlink for obtaining stream URLs, ffmpeg for audio processing, and OpenAI's Whisper (or faster-whisper) for speech recognition.

## Architecture

### Core Components

#### CLI Components
- **translator.py**: Main CLI application with streaming logic
- **vad.py**: Voice Activity Detection using Silero VAD model to filter silent audio
- **RingBuffer class**: Circular buffer implementation for managing audio history and preventing repetition loops

#### GUI Components  
- **gui_translator.py**: GUI application entry point
- **gui/main_window.py**: Main PySide6 interface with real-time transcript display
- **gui/audio_worker.py**: QThread-based audio processing worker
- **gui/model_manager.py**: Handles model detection, loading, and switching
- **gui/export_manager.py**: Multi-format export system (TXT, SRT, JSON, CSV)
- **gui/panels/**: Main window building blocks (connection bar, settings panel, transcript panel, collapsible sections)
- **gui/style/**: Design tokens, the generated Qt stylesheet, and transcript HTML rendering
- **install_gui.py**: Installation check and setup script
- **Audio Pipeline**: streamlink → ffmpeg → numpy audio processing → Whisper transcription → Qt signals → GUI display

### New Core Components (v1.0.7+)

- **core/config.py**: Type-safe configuration management using dataclasses with validation
- **core/performance_monitor.py**: Real-time performance metrics and scoring system
- **core/process_manager.py**: Robust process management with timeout handling
- **core/retry_policy.py**: Offline retry policy shared by the CLI and GUI stream loops
- **core/auto_save.py**: Automatic transcript saving with crash recovery
- **core/states.py**: Application state management and reconnection strategies
- **core/utils.py**: Utility functions for device detection and platform optimization

### Key Dependencies

- **streamlink**: Extracts stream URLs from various platforms (Twitch, etc.)
- **ffmpeg-python**: Audio processing and format conversion  
- **whisper**: OpenAI's speech recognition model
- **faster-whisper**: Optional high-performance alternative (~4x faster, ~2x less memory)
- **torch**: PyTorch for VAD and model inference
- **numpy**: Audio data manipulation
- **PySide6**: Qt6 framework for GUI application (GUI only)

## Development Commands

### Setup

#### For GUI Application
```bash
# Activate virtual environment (REQUIRED)
source .venv/bin/activate    # macOS/Linux
.venv\Scripts\activate       # Windows

# Run installation checker and setup
python install_gui.py

# OR manual setup:
pip install -r requirements-gui.txt

# Verify CUDA installation (optional, for GPU acceleration)
nvcc --version
```

#### For CLI Only
```bash
# Activate virtual environment (REQUIRED)
source .venv/bin/activate    # macOS/Linux
.venv\Scripts\activate       # Windows

# Install dependencies (requires CUDA and ffmpeg system dependencies)
pip install -r requirements.txt

# Verify CUDA installation
nvcc --version
```

### Running the Application

#### GUI Application (Recommended)

**Easy Startup (All-in-One):**
```bash
# Use the convenient startup script (handles everything automatically)
./start_gui.sh                    # macOS/Linux
# OR
python start_gui.py               # Cross-platform
# OR
start_gui.bat                     # Windows
```

**Manual Startup:**
```bash
# Activate virtual environment first
source .venv/bin/activate    # macOS/Linux
.venv\Scripts\activate       # Windows

# Launch GUI application
python gui_translator.py
```

**GUI Features:**
- Real-time transcript display with timestamps
- Model selection (OpenAI Whisper and faster-whisper support)
- Configuration panel with all CLI options
- Multi-format export (TXT, SRT, JSON, CSV)
- Modern dark theme interface
- Settings persistence
- **Proxy support**: HTTP/HTTPS/SOCKS4/SOCKS5 proxy configuration to bypass advertisements
  - Configurable via "Proxy Settings" tab
  - Authentication support (username/password)
  - Connection testing functionality
- **Stream Overlay Mode**: Perfect for overlaying on Twitch streams
  - Transparency slider (10%-100% opacity)
  - Minimal mode showing only transcript
  - Always-on-top window option
  - Frameless overlay for distraction-free viewing

#### Command Line Interface
```bash
# Activate virtual environment first
source .venv/bin/activate    # macOS/Linux
.venv\Scripts\activate       # Windows

# Basic usage
python translator.py twitch.tv/channelname

# With faster-whisper (requires model conversion)
python translator.py URL --use_faster_whisper --faster_whisper_model_path path/to/ct2/model

# Direct URL (bypass streamlink)  
python translator.py URL --direct_url

# Disable voice activity detection
python translator.py URL --disable_vad
```

### Key Configuration Options

- `--model`: Whisper model size (tiny, small, medium, large)
- `--task`: transcribe (keep original) or translate (to English)
- `--interval`: Seconds between model calls (default 5)  
- `--history_buffer_size`: Seconds of context for conditioning
- `--beam_size`: Beam search width (0 for greedy)

#### Proxy Configuration (GUI Only)
The GUI application includes comprehensive proxy support:

- **Proxy Types**: HTTP, HTTPS, SOCKS4, SOCKS5
- **Authentication**: Optional username/password credentials
- **Testing**: Built-in connection testing via "Test Connection" button
- **Use Cases**: Bypass advertisements, corporate firewalls, regional restrictions
- **Configuration**: Access via "Proxy Settings" tab in the GUI configuration panel

#### Stream Overlay Usage
For overlaying transcripts on Twitch streams or other content:

1. **Setup Transparency**: Use the transparency slider to make the window semi-transparent (recommended: 70-85%)
2. **Enable Always On Top**: Click "📌 Stay On Top" to keep the window above your stream
3. **Switch to Minimal Mode**: Click "📺 Minimal Mode" for a clean overlay showing only the transcript
4. **Position Window**: Drag the minimal overlay to your preferred screen position
5. **Start Transcription**: Connect to your stream URL and enjoy real-time captions

**Overlay Tips**:
- Use 75% transparency for good balance between visibility and see-through
- Position the overlay in a corner or bottom of the screen
- Minimal mode removes all distractions - perfect for streaming overlays
- The transcript text remains highly readable even with transparency

## Implementation Notes

### Audio Processing Flow
1. **Stream Extraction**: streamlink obtains actual stream URL from platform URL
2. **Audio Capture**: ffmpeg converts stream to 16kHz mono PCM
3. **VAD Filtering**: Silero VAD skips silent segments to reduce processing
4. **Buffering**: RingBuffer manages audio chunks and text history
5. **Transcription**: Whisper processes audio with optional context conditioning
6. **Output**: Timestamped transcription/translation to console

### Signal Handling
The application properly handles SIGINT (Ctrl+C) to terminate both ffmpeg and streamlink child processes.

### Buffer Management
- Audio buffer stores recent audio chunks for context
- Text buffer stores previous transcriptions for conditioning
- Buffers are cleared on repetition detection or unreliable segments (high temperature/no_speech_prob)

### Faster-Whisper Integration
When using `--use_faster_whisper`, the code switches to the faster-whisper library which requires CTranslate2 model format. Models must be converted separately using faster-whisper tools.

## Development and Testing Commands

### Running Tests
```bash
# No pytest suite - each test_*.py is a standalone script that prints PASS/FAIL.
# GUI tests run headless with QT_QPA_PLATFORM=offscreen.
python test_runtime_smoke.py          # config, CLI backend args, HTML escaping, SRT export
python test_offline_retry_policy.py   # CLI/GUI offline retry behaviour
python test_minimal_gui.py            # main window, stylesheet, panels, detachable window
python test_search_filters.py         # transcript search and filters

# Quick GUI functionality test
python quick_gui_test.py

# Debug device detection issues
python debug_device_detection.py
```

### Installation and Setup
```bash
# Check and install GUI dependencies (RECOMMENDED FIRST STEP)
python install_gui.py

# Create virtual environment
python -m venv .venv

# Install all dependencies
pip install -r requirements.txt         # CLI only
pip install -r requirements-gui.txt     # GUI + CLI
```

### Debugging and Troubleshooting
```bash
# Check Python compatibility and dependency status
python install_gui.py

# Debug CUDA/device detection issues
python debug_device_detection.py

# Test specific components
python quick_gui_test.py
```

## Core Implementation Details

### Configuration Architecture (v1.0.7+)
The `StreamConfig` class in `core/config.py` provides type-safe configuration management:
- **Dataclass-based**: Uses Python dataclasses for type safety and validation
- **Modular Configuration**: Separate config classes for model, audio, reconnection, etc.
- **Validation**: Post-init validation with specific error messages
- **Legacy Compatibility**: `to_dict()` and `from_dict()` methods for backward compatibility

### Performance Monitoring (v1.0.7+)
The `PerformanceMonitor` class in `core/performance_monitor.py` tracks real-time metrics:
- **Delay**: time from a chunk's last sample arriving (timestamped by `core/audio_reader.py`) to its caption
- **Processing Time / Real-time factor**: model time per chunk and per second of audio
- **Queue Size**: audio still waiting in the reader's buffer, in intervals
- **Score System**: 0-100 performance scoring with color-coded UI indicators
- **Memory Efficient**: Rolling window of recent metrics to prevent memory growth

**Streaming captions (experimental, GUI only, off by default):** `core/streaming.py` re-transcribes a
growing buffer every 0.5 s with word timestamps and shows words once two consecutive passes agree
(LocalAgreement-2). Median word latency ~1.3 s vs ~2.6 s in 5 s chunk mode on an RTX 5090 with large-v3;
on CPU it is slower than chunk mode. Faster-Whisper only; Interval and Dual Processing are ignored.

`core/audio_reader.py` (`PcmReader`) drains ffmpeg on a background thread for both CLI and GUI. When the
model falls behind it merges up to 3 intervals per call, and beyond 30 s of backlog it skips old audio to
return to live.

### Process Management (v1.0.7+)
The `ProcessManager` class in `core/process_manager.py` ensures robust cleanup:
- **Graceful Shutdown**: SIGTERM followed by timeout
- **Force Termination**: SIGKILL fallback for unresponsive processes
- **Pipe Management**: Proper closure of stdin/stdout/stderr pipes
- **Cross-Platform**: Consistent behavior across Windows and Unix-like systems

### RingBuffer Implementation
The `RingBuffer` class in `translator.py` is crucial for preventing repetition loops:
- Maintains circular buffer of audio chunks and text history
- Detects repetition patterns with `has_repetition()` method
- Automatically clears when unreliable segments detected (high temperature/no_speech_prob)
- Size controlled by `--history_buffer_size` parameter

### QThread Architecture (GUI)
- **AudioWorker**: Main processing thread that runs audio pipeline without blocking GUI
- **DetachableTranscriptWindow**: Overlay-capable window with transparency and always-on-top features
- **ModelManager**: Handles Whisper model loading and switching between OpenAI/faster-whisper
- **ExportManager**: Multi-format transcript export (TXT, SRT, JSON, CSV)
- **Smart Auto-Scroll**: Intelligent scrolling that pauses when user scrolls up to read earlier messages

### Stream Connection Management
`core/stream_source.py` (`open_stream_audio()`) is shared by the CLI (`translator.open_stream()`) and
the GUI (`AudioWorker.open_stream_with_proxy()`, which adds proxy/token settings):
- Streamlink runs **in-process**: the stream is resolved once and its reader is piped into ffmpeg
  (no streamlink subprocess).
- **Twitch low latency** is on by default (GUI checkbox "Twitch Low Latency", CLI `--disable_low_latency`);
  it delivers audio ~4-5 s closer to live.
- ffmpeg's input analysis is capped at 1 s so audio starts promptly.
- Offline retries use `core/retry_policy.py`.

### Cross-Platform Compatibility
- **macOS**: Automatic compute type optimization (`int8` instead of `float16` for faster-whisper)
- **CUDA Detection**: Automatic fallback to CPU when CUDA unavailable
- **Dependencies**: Separate requirement files for CLI-only vs GUI applications

## Signal Handling and Process Management

Both CLI and GUI properly handle process termination:
- SIGINT (Ctrl+C) handling terminates ffmpeg and streamlink child processes
- GUI uses QThread-based `AudioWorker` for non-blocking audio processing
- Proper cleanup prevents zombie processes

## Auto-Reconnection Feature (NEW!)

Stream Whisperer now includes robust automatic reconnection capabilities:

### GUI Auto-Reconnection
- **Settings Panel**: Configure in "Basic Settings" → "Auto-Reconnection" section
- **Real-time Controls**: Enable/disable, set max attempts and delays
- **Force Reconnect**: Manual reconnection button for immediate retry
- **Status Indicators**: Clear feedback on connection status and retry attempts
- **Smart Notifications**: Success/failure alerts with detailed information

### CLI Auto-Reconnection
```bash
# Auto-reconnection enabled by default
python translator.py twitch.tv/channel

# Custom settings
python translator.py twitch.tv/channel \
  --max_reconnect_attempts 10 \
  --reconnect_delay 5 \
  --disable_exponential_backoff

# Disable auto-reconnection
python translator.py twitch.tv/channel --disable_auto_reconnect
```

### Key Features
- **Automatic Detection**: Connection loss detected within seconds
- **Exponential Backoff**: Smart delay scaling to reduce server load
- **Configurable Strategy**: Customizable retry attempts and delays  
- **Resource Efficiency**: Models remain cached between reconnections
- **User Control**: Manual override with force reconnection option

See `docs/features/AUTO_RECONNECTION.md` for detailed configuration and usage information.

## Common Issues and Debugging

### Installation Issues
- **Missing dependencies**: Always run `python install_gui.py` first for dependency checking
- **Virtual environment**: Always activate `.venv` before running - startup scripts handle this automatically
- **PySide6 issues**: GUI requires PySide6 >= 6.9.0; CLI works without it

### Runtime Issues
- **CUDA errors**: Use `python debug_device_detection.py` to check GPU availability
- **Stream access**: Some streams may require specific quality settings via `--preferred_quality`
- **Repetition loops**: Increase beam_size or reduce history_buffer_size if stuck in loops
- **Performance**: Use faster-whisper for real-time processing on lower-end hardware
- **Connection drops**: Auto-reconnection feature now handles temporary network issues automatically

### Platform-Specific Issues
- **macOS GPU**: Automatic MPS fallback and compute type optimization
- **Windows paths**: Use `start_gui.bat` instead of shell scripts
- **Linux audio**: May require additional ALSA/PulseAudio packages

### Development Workflow
1. **Setup**: `python install_gui.py` → activate venv → install requirements
2. **Testing**: Use `quick_gui_test.py` for rapid component testing
3. **Debugging**: Use `debug_device_detection.py` for hardware issues
4. **Running**: Prefer startup scripts (`start_gui.sh`, `start_gui.py`, `start_gui.bat`)

## Latest Changes (v1.0.7)

### Major New Features
- **Smart Auto-Scroll**: Transcript display pauses auto-scroll when user scrolls up to read earlier messages
- **Performance Monitoring**: Real-time metrics with delay, processing time, and performance scoring
- **Enhanced Auto-Save**: Robust transcript saving with crash recovery and immediate saving
- **Process Management**: Improved process cleanup with timeout handling and force termination

### New Architecture Components
- **core/ Module**: Modularized core functionality for better maintainability
- **Type-Safe Configuration**: Dataclass-based configuration with validation
- **Resource Management**: Centralized process and thread management
- **Stream Connection**: Dedicated stream management with proxy support

See `changelog/v1.0.7_CHANGELOG.MD` for complete details.
