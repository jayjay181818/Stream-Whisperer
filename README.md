# Stream Whisperer

**Real-time transcription and translation for livestreams with a modern GUI interface**

Stream Whisperer is a powerful application that provides real-time transcription and translation of audio from livestreams. It uses [Streamlink](https://github.com/streamlink/streamlink) to extract audio from various streaming platforms and OpenAI's [Whisper](https://github.com/openai/whisper) (or [faster-whisper](https://github.com/guillaumekln/faster-whisper)) for AI-powered transcription and translation.

## ✨ Key Features

### 🖥️ **Modern GUI Interface**
- **Interactive Dashboard**: Real-time transcript with timestamps, search and filters
- **Stream Controls**: Start/stop, quality selection, and model switching
- **Export Options**: Save transcripts in multiple formats (TXT, SRT, JSON, JSONL, CSV)
- **Transparency Mode**: Detachable overlay window for streaming setups
- **Dark Theme**: One built-in dark theme

### 🚀 **Advanced AI Capabilities**
- **Dual Engine Support**: Choose between OpenAI Whisper and faster-whisper
  - **faster-whisper**: ~4x faster inference, ~50% less memory usage
  - **OpenAI Whisper**: Original implementation with broad compatibility
- **Smart Model Picker**: GUI automatically detects and lists available models
- **Hardware Acceleration**: 
  - **Metal (Apple Silicon)**: ~15x faster on M1/M2/M3/M4 Macs via whisper.cpp
  - **CUDA (NVIDIA)**: GPU acceleration with automatic fallback to CPU
  - **MPS (Apple)**: Metal Performance Shaders for PyTorch models
- **Voice Activity Detection**: Silero VAD for improved accuracy
- **Language Auto-Detection**: Supports 100 languages

### 🔄 **Robust Connectivity**
- **Auto-Reconnection**: Handles temporary network issues automatically
- **Fixed Retry Policy**: Retries every 10 s; gives up 2 minutes after a live stream drops
- **Connection Monitoring**: Real-time status updates and manual retry options
- **Resource Efficiency**: Models stay loaded between reconnections

### 🎥 **Stream Platform Support**
Supports all platforms compatible with Streamlink, including:
- Twitch
- YouTube Live
- Facebook Live
- And [many more](https://streamlink.github.io/plugins.html)

## What's new in v1.3.0

Model downloads show their progress, can be cancelled, and continue where they left off. Closing the
window while a model loads no longer makes you wait.
[Read the v1.3.0 changelog](changelog/v1.3.0_CHANGELOG.MD).

## Earlier releases

### v1.2.1

Fixes a hang on Windows when FFmpeg was installed through Chocolatey.
[Read the v1.2.1 changelog](changelog/v1.2.1_CHANGELOG.MD).

### v1.2.0

Audio is cut at natural pauses, so fewer words are split. There are more models, all 100 Whisper
languages, and an overlay you can resize with adjustable caption size.
[Read the v1.2.0 changelog](changelog/v1.2.0_CHANGELOG.MD).

### v1.1.4

Your Twitch token and proxy password move to the system credential store. A proxy that can't be used
stops the connection instead of being skipped. Recordings from other sites play once from start to
finish, and silent streams reconnect. [Read the v1.1.4 changelog](changelog/v1.1.4_CHANGELOG.MD).

### v1.1.3

Stop and Close keep the window responsive while the current operation finishes. A brief outage
no longer opens a dialog that cancels the retry. A failed save leaves the last complete transcript
in place, and recordings run once through the end. [Read the v1.1.3 changelog](changelog/v1.1.3_CHANGELOG.MD).

### v1.1.2

The app restores saved preferences without overwriting them. The detached overlay follows new
captions, search preserves colours, and choosing a source language works with bilingual captions.
The retry timer resets when audio arrives. [Read the v1.1.2 changelog](changelog/v1.1.2_CHANGELOG.MD).

### v1.1.0

- **Faster captions**: Twitch low-latency mode (on by default) delivers audio ~4.5 s closer to live,
  and connecting takes ~2 s instead of ~10 s
- **Less work per chunk**: faster voice detection, no torch at startup, ctranslate2 4.8.2 with native
  RTX 50-series support, and dual processing only when you display the original text
- **Keeps up on slow hardware**: merges chunks when behind and skips ahead instead of lagging forever
- **New options**: Lock Language After Detection, and experimental Streaming Captions (~1.3 s word latency on a fast GPU)
- **Fixes**: Force Reconnect, Stop, greedy decoding, transcript filters

Full details: [changelog/v1.1.0_CHANGELOG.MD](changelog/v1.1.0_CHANGELOG.MD)

**v1.1.1** corrects the developer guide and the startup scripts' troubleshooting tips; the app itself is
unchanged. See [changelog/v1.1.1_CHANGELOG.MD](changelog/v1.1.1_CHANGELOG.MD).

## 🔧 System Requirements

### Prerequisites
1. **Python 3.10 or later** (tested with Python 3.12 on Windows)
2. **FFmpeg** - [Download and add to PATH](https://ffmpeg.org/download.html)
3. **Hardware Acceleration** (optional):
   - **CUDA 12.1+** for NVIDIA GPU acceleration
   - **Apple Silicon** (M1/M2/M3/M4) for Metal acceleration

### Hardware Recommendations
- **CPU**: Modern multi-core processor (Intel i5/AMD Ryzen 5+)
- **RAM**: 8GB+ (16GB+ for large models)
- **GPU**: 
  - **Apple Silicon**: M1/M2/M3/M4 Macs (Metal acceleration via whisper.cpp)
  - **NVIDIA**: GPU with 4GB+ VRAM (CUDA acceleration)
  - **CPU-only**: Supported on all systems

## 📦 Quick Start

### 1. Clone and Setup
```bash
git clone https://github.com/jayjay181818/Stream-Whisperer.git
cd Stream-Whisperer

# Create virtual environment
python -m venv .venv

# Activate virtual environment
# Windows:
.venv\Scripts\activate
# Linux/Mac:
source .venv/bin/activate
```

### 2. Install Dependencies
```bash
# Automated installation with smart hardware detection
# Detects Apple Silicon for Metal, NVIDIA GPUs for CUDA
python install_gui.py
```

**Installation Options:**
- **Apple Silicon Macs**: Automatically offers Metal acceleration (~15x faster)
- **NVIDIA GPU Systems**: Automatically offers CUDA acceleration
- **Other Systems**: CPU-only with faster-whisper optimizations

The installer reinstalls PyTorch on every run and installs the versions listed in
`requirements-gui.txt`. Press **Ctrl+C** to cancel. If a step fails, it lists the step and exits with an error.

### 3. Launch the Application
```bash
# GUI Mode (Recommended)
python gui_translator.py

# Or use the smart launcher
python start_gui.py
```

### 4. Alternative: Command Line Mode
```bash
python translator.py twitch.tv/your_channel
```

## 📚 Usage Guide

### GUI Interface

1. **Launch the GUI**: Run `python gui_translator.py`
2. **Enter Stream URL**: Paste your stream URL (e.g., `twitch.tv/channel`)
3. **Configure Settings**:
   - Choose a model and its backend from the **Model** menu. Windows uses faster-whisper.
   - **Mode**: Select transcription or translation mode
   - **Language**: Set language (auto-detect or specific)
   - **Performance**: Configure quality and intervals
4. Click **Connect** to start streaming.
5. Select a format below the transcript and click **Export**.

### Recordings and saved captions

- For a local media file, enter the path and enable **Direct URL**. Leave Direct URL off for a
  Twitch video or clip page. Known recordings use the full audio and stop at the end.
- For other sites and direct links, the app checks what the server delivers: a finished playlist or a
  file with a known size is a recording. Anything it can't identify uses the live policy. Disable
  auto-reconnection for a one-off stream like that.
- Streamlink opens YouTube live streams but refuses many finished YouTube videos.
- Choose **Auto-Save** before connecting to keep a transcript file per session. Each update replaces
  the previous file only after a complete write. If a write fails, keep the app open for the retry
  or use **Export** to save to a different location.
- Manual exports include all captions since **Clear**, including filtered captions. JSON, JSONL
  and CSV include source text, translation and confidence when available. To capture both languages
  in translation mode, enable **Dual Processing** and select **Both Languages**. Experimental
  streaming captions do a single pass.
- SRT timings start at the beginning of decoded audio. In chunk mode each subtitle spans the
  processing interval or the shorter final chunk. Streaming mode uses word timings. Silent audio
  counts towards the timeline. Offline waiting and model loading do not.
- Optional GUI logs contain session events. **DEBUG** adds caption timings. Log files are separate
  from transcripts and start when you connect.

### Transparency Overlay

Perfect for streamers who want to show transcripts on-screen:

1. Click **Detach** below the transcript
2. Adjust transparency with the slider
3. Drag the top strip to move the overlay, and any edge or corner to resize it. It opens in the same
   place and size next time, or on the main screen if its monitor is no longer connected
4. Use **A−** and **A+** to change the caption size, which is remembered too
5. The overlay stays on top and shows live transcripts. Click **Attach** to bring them back

**Minimal Mode** shrinks the main window to just the captions. Drag its top strip to move it, and click
**Exit Minimal Mode** (or press Escape) to return to the full window.

### Command Line Interface

```bash
# Basic usage
python translator.py twitch.tv/forsen

# With custom settings
python translator.py twitch.tv/forsen --model medium --language en --interval 3

# Using faster-whisper for better performance
python translator.py twitch.tv/forsen --use_faster_whisper --faster_whisper_device cuda

# Write subtitles for a local recording
python translator.py "recording.mp4" --direct_url --task transcribe --save_transcripts --transcript_format srt
```

## ⚙️ Configuration Options

### Model Selection

**Engine Comparison:**
| Feature | OpenAI Whisper | faster-whisper | whisper.cpp (Metal) |
|---------|----------------|----------------|-----------------|
| **Speed** | Standard | ~4x faster | ~15x faster (Apple Silicon) |
| **Memory** | Standard | ~50% less usage | Low usage |
| **Accuracy** | Excellent | Identical | Excellent |
| **Compatibility** | Broad | Requires CTranslate2 | Apple Silicon only |
| **Installation** | Standard pip | Standard pip | Integrated in installer |

**Model Sizes (Both Engines):**
| Model | Size | Speed | Accuracy | VRAM Usage |
|-------|------|-------|----------|------------|
| `tiny` | 75 MB | Fastest | Good | ~1GB |
| `base` | 145 MB | Very fast | Fair | ~1GB |
| `small` | 485 MB | Fast | Better | ~2GB |
| `medium` | 1.5 GB | Moderate | Great | ~5GB |
| `large-v2`, `large-v3` (`large`) | 3 GB | Slower | Best | ~10GB |
| `large-v3-turbo` (`turbo`) | 1.6 GB | Fast | Great | ~6GB |

- Turbo models can't translate. Use them with the **transcribe** task.
- Models ending in `.en`, and the `distil-` models, only understand English. The `distil-` models need
  faster-whisper.

### Command Line Options

| Option | Default | Description |
|--------|---------|-------------|
| `--model` | `small` | Whisper model (see the table above; `--help` lists them all) |
| `--task` | `translate` | transcribe (original language) or translate (to English) |
| `--language` | `auto` | Source language as a name or code, such as `Japanese` or `ja` |
| `--interval` | `5` | Processing interval in seconds, from 1 to 30 |
| `--preferred_quality` | `audio_only` | Stream quality preference |
| `--disable_low_latency` | `False` | Turn off Twitch low-latency streaming |
| `--lock_language` | `False` | Stop auto-detecting once the language is stable |
| `--use_faster_whisper` | `False` | Use faster-whisper implementation |
| `--disable_vad` | `False` | Disable voice activity detection |

## 🔄 Auto-Reconnection

The first decoded audio establishes a connection. The app retries an offline channel every
10 seconds until audio arrives. After a live stream drops, it retries for up to 120 seconds.
**Force Reconnect** skips the current wait. The model and transcript stay open across attempts.

Missing FFmpeg, unsupported addresses and failed model loads end the session with an error.
Windows checks the CUDA driver in a separate process. A failed driver check or failed first
faster-whisper CUDA decode switches the session to CPU. The status bar shows the active device.
The next session checks again.

**Stop** requests cancellation. **Connect** becomes available when the old worker has finished.
Closing the window also waits for cleanup. An in-progress model load or network call can take time.
Use **Ctrl+C** in the CLI to stop and finish pending saves. See the
[reconnection guide](docs/features/AUTO_RECONNECTION.md).

### Configuration
```bash
# Enable auto-reconnection (default)
python translator.py twitch.tv/channel

# Disable if not needed
python translator.py twitch.tv/channel --disable_auto_reconnect
```

## 🚀 Performance Optimization

### Metal Acceleration (Apple Silicon - **Fastest Option**)

**Metal acceleration provides the best performance on Apple Silicon Macs:**
- **🚀 ~15x faster than CPU** - Real-time transcription with minimal latency
- **💻 Optimized for Apple Silicon** - Runs on the GPU through Metal
- **💾 Low memory usage** - Efficient model loading and inference
- **🎯 Perfect accuracy** - Same quality as other Whisper implementations

**How to Enable Metal:**

1. **Installation**: Metal is offered automatically on Apple Silicon during `python install_gui.py`
2. **GUI Mode**: Select "small (Whisper.cpp - METAL ACCELERATION)" from the model dropdown
3. **Requirements**: macOS with Apple Silicon (M1/M2/M3/M4)

### Using faster-whisper (Cross-Platform Performance)

**faster-whisper provides dramatic performance improvements:**
- **🚀 4x faster inference** - Real-time transcription even on modest hardware
- **💾 50% less memory usage** - Run larger models on the same GPU
- **🎯 Identical accuracy** - Same quality as OpenAI Whisper
- **⚡ Better GPU utilization** - Optimized CUDA kernels

**How to Enable:**

1. **GUI Mode**: 
   - Choose an entry labelled **Faster-Whisper** in the **Model** menu.
   
2. **Command Line**: 
   ```bash
   python translator.py twitch.tv/channel --use_faster_whisper
   ```

3. **Already Included**: faster-whisper is pre-installed with requirements

### Hardware Acceleration Summary

| Platform | Best Option | Performance Gain | Installation |
|----------|-------------|------------------|-------------|
| **Apple Silicon** | Metal (whisper.cpp) | ~15x faster | Auto-detected |
| **NVIDIA GPU** | faster-whisper + CUDA | ~4x faster | Auto-detected |
| **CPU Only** | faster-whisper | ~2x faster | Included |

### Hardware Acceleration Details

- **Metal (Apple Silicon)**: Automatically detected and configured on M1/M2/M3/M4 Macs
- **CUDA (NVIDIA)**: Automatically detected for CUDA 12.1+ systems
- **MPS (Apple)**: Metal Performance Shaders for PyTorch models on Apple Silicon
- **AMD GPUs**: No installer option or built-in support; expect the app to use the CPU
- **CPU Fallback**: Automatic if no hardware acceleration detected

### Memory Optimization

- **Use Metal acceleration**: Best performance on Apple Silicon with low memory usage
- **Switch to faster-whisper**: Instant 50% memory reduction on other platforms
- **Use smaller models**: Start with 'small' for real-time performance
- **Enable VAD**: Process only speech segments to reduce load
- **Adjust intervals**: Longer intervals = less frequent processing

## 📤 Export Formats

The GUI supports multiple export formats:

- **TXT**: Plain text with timestamps
- **SRT**: Standard subtitle format for video editing
- **JSON**: Structured data with metadata
- **JSONL**: One JSON object per line
- **CSV**: Opens in Excel and other spreadsheets, including Japanese and other non-Latin text

## 🛠️ Development & Advanced Usage

### Project Structure
```
Stream Whisperer/
├── gui/                    # GUI components
│   ├── main_window.py     # Main interface
│   ├── audio_worker.py    # Audio processing thread
│   ├── export_manager.py  # Export functionality
│   └── model_manager.py   # Model management
├── gui_translator.py      # GUI entry point
├── translator.py          # CLI entry point
├── install_gui.py         # Installation script
└── requirements-gui.txt   # Dependencies
```

### Custom Models

For a local CTranslate2 model, point faster-whisper at the model directory.
The CLI accepts a model name such as `small` for `--model`.

```bash
python translator.py URL --use_faster_whisper --faster_whisper_model_path /path/to/model
```

## 🐛 Troubleshooting

### Common Issues

**"FFmpeg not found"**
- Install FFmpeg and add to system PATH
- Restart terminal/command prompt after installation

**"CUDA out of memory" / Performance Issues**
- **Apple Silicon**: Use Metal acceleration for best performance (~15x faster)
- **NVIDIA GPU**: Switch to faster-whisper (uses 50% less VRAM)
- **Use smaller model**: Try 'small' or 'tiny'
- **Close other applications**: Free up GPU memory
- **Enable VAD**: Reduce processing load

**Metal Acceleration Issues (Apple Silicon)**
- Ensure you're running on Apple Silicon (M1/M2/M3/M4)
- Try reinstalling: `pip install --upgrade pywhispercpp`
- Fallback to MPS or CPU if Metal fails
- Check that macOS is up to date

**"Connection failed"**
- Check internet connectivity
- Verify stream URL is correct and live
- Try different quality settings

**GUI won't start**
- Ensure PySide6 is installed: `pip install PySide6`
- Check that Python is version 3.10 or later
- Run `python install_gui.py` for full setup

### Getting Help

1. Check the connection status in the GUI
2. Review the Debug Log section in the settings panel
3. Run `python debug_device_detection.py` for system diagnostics

## 📝 License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

## 🙏 Acknowledgments

- [stream-translator](https://github.com/fortypercnt/stream-translator) by fortypercnt - The project Stream Whisperer is built on (MIT License)
- [OpenAI Whisper](https://github.com/openai/whisper) - Core transcription engine
- [faster-whisper](https://github.com/guillaumekln/faster-whisper) - Performance optimizations
- [Streamlink](https://github.com/streamlink/streamlink) - Stream extraction
- [Silero VAD](https://github.com/snakers4/silero-vad) - Voice activity detection
- [audioWhisper](https://github.com/Awexander/audioWhisper) - Original inspiration

## 🔗 Links

- **Documentation**: See included markdown files for detailed guides
- **Issues**: Report bugs and request features on GitHub

---

**Ready to transcribe the world? Start with Stream Whisperer! 🌍🎙️**