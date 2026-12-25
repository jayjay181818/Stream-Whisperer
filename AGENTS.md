# AGENTS.md

This file provides guidance to coding agents working in this repository.

## Project Overview

Stream Whisperer transcribes and translates livestream audio in real time. It has a PySide6 GUI (`gui_translator.py`) and a command-line version (`translator.py`), and combines streamlink for stream URLs, ffmpeg for audio, and a Whisper backend for speech recognition.

## Architecture

### Core Components

#### CLI Components
- **translator.py**: Main CLI application with streaming logic
- **vad.py**: Voice Activity Detection using Silero VAD model to filter silent audio

#### GUI Components  
- **gui_translator.py**: GUI application entry point
- **gui/main_window.py**: Main PySide6 interface with real-time transcript display
- **gui/audio_worker.py**: QThread-based audio processing worker
- **gui/model_manager.py**: Handles model detection, loading, and switching
- **gui/export_manager.py**: Multi-format export system (TXT, SRT, JSON, JSONL, CSV)
- **gui/panels/**: Main window building blocks (connection bar, settings panel, transcript panel, collapsible sections)
- **gui/style/**: Design tokens, the generated Qt stylesheet, and transcript HTML rendering
- **install_gui.py**: Interactive installer; reinstalls PyTorch on every run, then the pinned requirements
- **Audio Pipeline**: streamlink → ffmpeg → numpy audio processing → Whisper transcription → Qt signals → GUI display

### Core Modules

- **core/config.py**: Configuration dataclasses; the apps use only `AutoSaveConfig`
- **core/performance_monitor.py**: Real-time performance metrics and scoring system
- **core/process_manager.py**: Robust process management with timeout handling
- **core/stream_source.py**: Opens the stream in-process and pipes it into ffmpeg (CLI and GUI)
- **core/audio_reader.py**: Background ffmpeg reader with catch-up when processing falls behind
- **core/streaming.py**: Experimental streaming captions (GUI only)
- **core/captions.py**: The transcription loop shared by the CLI and GUI (`transcribe_chunks()`): chunks, silence, context, language lock and failed chunks. Change caption behaviour here, not in the apps. Only streaming mode has its own loop, in `gui/audio_worker.py`.
- **core/model_download.py**: Downloads models in a separate process, so progress is visible and Stop can end it at once. Partial downloads resume. The whisper.cpp bindings still download their own models.
- **core/retry_policy.py**: Offline retry policy shared by the CLI and GUI stream loops
- **core/auto_save.py** keeps one transcript per run and retries unsaved entries.
- **core/transcript_io.py** writes atomic UTF-8 snapshots and timed SRT files for both applications. CSV files use `CSV_ENCODING` (UTF-8 with a byte order mark, for Excel); other formats have no mark.
- **core/whisper_cpp.py** adapts pywhispercpp and whispercpp language and translation options.
- **core/repetition.py** tells real repeated speech from Whisper's repetition loops (CLI and GUI).
- **core/secret_store.py** keeps the Twitch token and proxy password in the system credential store. GUI tests must import `gui_test_support`, which replaces it with an in-memory store.
- **core/segmenter.py** picks pauses to cut chunks at (CLI and GUI, not streaming captions).
- **core/whisper_options.py** lists the models and languages both apps offer and what each model can't do.
- **core/states.py**: Application state management and reconnection strategies
- **core/utils.py**: Utility functions for device detection and platform optimization

### Key Dependencies

- **streamlink**: Extracts stream URLs from various platforms (Twitch, etc.)
- **ffmpeg-python**: Audio processing and format conversion  
- **whisper**: OpenAI's speech recognition model (not installed on Windows)
- **faster-whisper**: CTranslate2 version of Whisper (~4x faster, ~2x less memory); the backend used on Windows, and the source of the Silero VAD model
- **torch**: Runs OpenAI Whisper; on Windows it also supplies the CUDA libraries faster-whisper loads
- **numpy**: Audio data manipulation
- **PySide6**: Qt6 framework for GUI application (GUI only)

## Development Commands

### Setup

#### For GUI Application
```bash
# Activate virtual environment (REQUIRED)
source .venv/bin/activate    # macOS/Linux
.venv\Scripts\activate       # Windows

# Interactive installer: picks a CUDA, Metal or CPU build, then reinstalls PyTorch and the
# pinned requirements every time, so don't run it just to check an environment.
# It exits non-zero if a step fails or is cancelled.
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

# Install dependencies (ffmpeg must be on PATH; CUDA is optional)
pip install -r requirements.txt

# Verify CUDA installation (optional, for GPU acceleration)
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
- Model selection (OpenAI Whisper, faster-whisper, and whisper.cpp on Apple Silicon)
- Settings panel for the common CLI options (not history buffer size, compute type or model path)
- Multi-format export (TXT, SRT, JSON, JSONL, CSV)
- Modern dark theme interface
- Settings persistence
- **Proxy support**: HTTP/HTTPS/SOCKS4/SOCKS5 proxy configuration to bypass advertisements
  - Set in the "Proxy & Twitch" section of the settings panel
  - Authentication support (username/password)
  - Connection testing functionality
- **Stream Overlay Mode**: Perfect for overlaying on Twitch streams
  - Transparency slider (0-100) on the detached transcript window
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

# With faster-whisper (downloads the --model size if no path is given)
python translator.py URL --use_faster_whisper

# Direct URL (bypass streamlink)  
python translator.py URL --direct_url

# Disable voice activity detection
python translator.py URL --disable_vad
```

### Key Configuration Options

- `--model`: Whisper model size (tiny, small, medium, large, large-v3; `.en` variants up to medium; default small)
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
- **Configuration**: The "Proxy & Twitch" section of the settings panel

## Implementation Notes

### Audio Processing Flow
1. **Stream Extraction**: streamlink obtains actual stream URL from platform URL
2. **Audio Capture**: ffmpeg converts stream to 16kHz mono PCM
3. **VAD Filtering**: Silero VAD skips silent segments to reduce processing
4. **Buffering**: RingBuffer manages audio chunks and text history
5. **Transcription**: Whisper processes audio with optional context conditioning
6. **Output**: Timestamped transcription/translation to console

### Buffer Management
- Audio buffer stores recent audio chunks for context
- Text buffer stores previous transcriptions for conditioning
- Both buffers are cleared when the text starts repeating or, with OpenAI Whisper, after an unreliable segment (high temperature or no_speech_prob)

### Faster-Whisper Integration
`--use_faster_whisper` switches to the faster-whisper library, which downloads the `--model` size on first use. To use a local CTranslate2 model instead, pass its folder with `--faster_whisper_model_path`. The CLI also uses faster-whisper on its own when OpenAI Whisper isn't installed.

## Development and Testing Commands

### Running Tests
```bash
# No pytest suite - each test_*.py is a standalone script that prints PASS/FAIL.
# GUI tests run headless with QT_QPA_PLATFORM=offscreen.
# Pass settings=temporary_settings() from gui_test_support to every test MainWindow.
# A default MainWindow reads and writes the real user's preferences.
python test_runtime_smoke.py          # config, CLI backend args, HTML escaping, SRT export
python test_gui_regressions.py        # temporary settings, overlays, filters, search, proxy checks
python test_audio_regressions.py      # local PCM, backend fallbacks, language, streaming, proxy URLs
python test_offline_retry_policy.py   # CLI/GUI offline retry behaviour
python test_session_lifecycle.py      # Qt worker ownership, retries, child process cleanup
python test_cli_sessions.py           # Ctrl+C, permanent failures, reconnect timing
python test_recordings.py             # ten-minute synthetic recording through FFmpeg and both apps
python test_transcript_safety.py      # interrupted writes, logs, metadata and subtitle timing
python test_minimal_gui.py            # main window, stylesheet, panels, detachable window
python test_search_filters.py         # transcript search and filters
python test_whisper_cpp_integration.py  # whisper.cpp backend (Metal parts are skipped off macOS)
python test_stream_sources.py         # recordings or live, stalled sources, radio (localhost servers)
python test_transcription_loop.py     # failed chunks, repeated speech, voice detection warnings
python test_secure_settings.py        # credential store, migration, prompt saving
python test_proxy_and_filter.py       # proxy refusals and leaks, Hide Native English
python test_models_and_loading.py     # model lists, languages, unsupported combinations
python test_segmenter.py              # pause cutting: exact samples, limits, caption times
python test_overlay_and_accessibility.py  # overlay, minimal mode, contrast, screen-reader names
python test_installer_and_csv.py      # installer failures (pip is faked), pins, CSV encoding, CI workflow

# .github/workflows/tests.yml runs every test_*.py on Windows and Linux for pull requests
# and pushes to testing and main. New test_*.py files are picked up automatically.

# These print results without checking them; read the output
python test_metal_language_detection.py
python quick_gui_test.py              # devices the GUI detects

# Debug device detection issues
python debug_device_detection.py
```

### Installation and Setup
```bash
# Create virtual environment
python -m venv .venv

# Install all dependencies
pip install -r requirements.txt         # CLI only
pip install -r requirements-gui.txt     # GUI + CLI
```

### Debugging and Troubleshooting
```bash
# Debug CUDA/device detection issues
python debug_device_detection.py

# Print the devices the GUI detects (always exits 0)
python quick_gui_test.py
```

## Core Implementation Details

### Configuration
- **CLI**: `cli()` in `translator.py` parses the options with `argparse` and passes them to `main()`.
- **GUI**: `MainWindow.get_config` in `gui/main_window.py` builds a plain dict that `AudioWorker` reads.
- `StreamConfig` in `core/config.py` isn't used by either app, so an option added there has no effect.

### Performance Monitoring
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
return to live. For known recordings, it holds back the producer at 30 seconds of buffered audio
and returns every interval, including the short tail. `is_recording` in `core/stream_source.py`
guesses from the address and `resolve_recording` replaces the guess with what the server delivers. A recorded source ends after its first playback.

### Process Management
`ProcessManager.cleanup_all()` requests termination for registered children, waits for a grace
period and kills survivors only when forced termination is enabled. All waits share a timeout.
It closes pipes only after the process has exited. The Streamlink reader is closed separately.

### RingBuffer Implementation
The `RingBuffer` class in `core/captions.py` holds recent audio chunks and text, and clearing it breaks repetition loops:
- Both buffers are cleared when `has_repetition()` finds repeated text or, with OpenAI Whisper, when a segment is unreliable (temperature of 0.5 or more, or no_speech_prob of 0.6 or more).
- `--history_buffer_size` sets the size in seconds (default 0). It is a CLI option; the GUI always uses 0.
- With faster-whisper, only the current chunk is transcribed, so `--history_buffer_size` has no effect.

### QThread Architecture (GUI)
- **AudioWorker**: Main processing thread that runs audio pipeline without blocking GUI
- **DetachableTranscriptWindow**: Overlay-capable window with transparency and always-on-top features
- **ModelManager**: Handles Whisper model loading and switching between OpenAI Whisper, faster-whisper and whisper.cpp
- **ExportManager**: Multi-format transcript export (TXT, SRT, JSON, JSONL, CSV)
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

FFmpeg is the long-running audio child process. Streamlink runs in-process. Device discovery
can also launch short-lived `nvidia-smi` or `core/cuda_probe.py` checks. The launchers read
PyTorch package metadata without initialising CUDA.

- The CLI restores the previous SIGINT handler when it exits. Each attempt cleans up the process
  and stream reader. The session finalises pending transcript writes on all exit paths.
- The GUI requests cancellation and holds the worker until `finished` and `wait(0)` confirm
  completion. Do not block the GUI on a join or destroy a running QThread.
- `load_faster_whisper_model` in `core/utils.py` probes a first CUDA decode and falls back
  to a fresh CPU instance on failure. Never reuse a CUDA model whose first encode failed.

## Auto-Reconnection

The CLI and GUI retry temporary failures every 10 seconds until the first PCM samples arrive.
After that they stop if the stream stays offline for 120 seconds. Opening a player or spawning
FFmpeg alone does not reset the timer. Setup errors end the session. The GUI offers **Force
Reconnect** to skip a pending delay. The CLI accepts `--disable_auto_reconnect`. Legacy attempt,
delay and backoff options are ignored. See `docs/features/AUTO_RECONNECTION.md`.

## Common Issues and Debugging

### Installation Issues
- **Missing dependencies**: Install only the missing package into `.venv`, at the version `requirements.txt` or `requirements-gui.txt` gives
- **Virtual environment**: Always activate `.venv` before running - startup scripts handle this automatically
- **PySide6 issues**: GUI requires PySide6 >= 6.9.0; CLI works without it

### Runtime Issues
- **CUDA errors**: Use `python debug_device_detection.py` to check GPU availability
- **Stream access**: Some streams may require specific quality settings via `--preferred_quality`
- **Repetition loops**: Increase beam_size or reduce history_buffer_size if stuck in loops
- **Performance**: Use faster-whisper for real-time processing on lower-end hardware
- **Connection drops**: The app retries on its own; see Auto-Reconnection for when it stops

### Platform-Specific Issues
- **macOS GPU**: Automatic MPS fallback and compute type optimization
- **Windows paths**: Use `start_gui.bat` instead of shell scripts
- **Linux audio**: May require additional ALSA/PulseAudio packages

### Development Workflow
1. **Setup**: Create and activate `.venv` → `python install_gui.py` or `pip install -r requirements-gui.txt`
2. **Testing**: Run the scripts under Running Tests
3. **Debugging**: Use `debug_device_detection.py` for hardware issues
4. **Running**: Prefer startup scripts (`start_gui.sh`, `start_gui.py`, `start_gui.bat`)
