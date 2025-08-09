# Stream Whisperer

**Real-time transcription and translation for livestreams with a modern GUI interface**

Stream Whisperer is a powerful application that provides real-time transcription and translation of audio from livestreams. It uses [Streamlink](https://github.com/streamlink/streamlink) to extract audio from various streaming platforms and OpenAI's [Whisper](https://github.com/openai/whisper) (or [faster-whisper](https://github.com/guillaumekln/faster-whisper)) for AI-powered transcription and translation.

## ✨ Key Features

### 🖥️ **Modern GUI Interface**
- **Interactive Dashboard**: Real-time transcript display with customizable fonts and themes
- **Stream Controls**: Start/stop, quality selection, and model switching
- **Export Options**: Save transcripts in multiple formats (TXT, SRT, JSON, CSV)
- **Transparency Mode**: Detachable overlay window for streaming setups
- **Dark Theme**: Professional interface optimized for extended use

### 🚀 **Advanced AI Capabilities**
- **Dual Engine Support**: Choose between OpenAI Whisper and faster-whisper
  - **faster-whisper**: ~4x faster inference, ~50% less memory usage
  - **OpenAI Whisper**: Original implementation with broad compatibility
- **Smart Model Picker**: GUI automatically detects and lists available models
- **GPU Acceleration**: CUDA support with automatic fallback to CPU
- **Voice Activity Detection**: Silero VAD for improved accuracy
- **Language Auto-Detection**: Supports 100+ languages

### 🔄 **Robust Connectivity**
- **Auto-Reconnection**: Handles temporary network issues automatically
- **Smart Retry Logic**: Exponential backoff with configurable attempts
- **Connection Monitoring**: Real-time status updates and manual retry options
- **Resource Efficiency**: Models stay loaded between reconnections

### 🎥 **Stream Platform Support**
Supports all platforms compatible with Streamlink, including:
- Twitch
- YouTube Live
- Facebook Live
- And [many more](https://streamlink.github.io/plugins.html)

## 🔧 System Requirements

### Prerequisites
1. **Python 3.8+** (3.9+ recommended)
2. **FFmpeg** - [Download and add to PATH](https://ffmpeg.org/download.html)
3. **CUDA 12.1+** (optional, for GPU acceleration)

### Hardware Recommendations
- **CPU**: Modern multi-core processor (Intel i5/AMD Ryzen 5+)
- **RAM**: 8GB+ (16GB+ for large models)
- **GPU**: NVIDIA GPU with 4GB+ VRAM (optional but recommended)

## 📦 Quick Start

### 1. Clone and Setup
```bash
git clone https://github.com/CHANGEME/stream-whisperer.git
cd stream-whisperer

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
# Automated installation with smart GPU detection
python install_gui.py
```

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
   - **Engine Selection**: Choose OpenAI Whisper or faster-whisper from dropdown
   - **Model Selection**: Pick from automatically detected models (tiny to large)
   - **Mode**: Select transcription or translation mode
   - **Language**: Set language (auto-detect or specific)
   - **Performance**: Configure quality and intervals
4. **Start Streaming**: Click "Start Stream" and watch real-time transcripts appear
5. **Export Results**: Use the export tab to save transcripts in your preferred format

### Transparency Overlay

Perfect for streamers who want to show transcripts on-screen:

1. Click **"Detach Window"** in the GUI
2. Adjust transparency with the slider
3. Position the overlay anywhere on screen
4. The overlay stays on top and shows live transcripts

### Command Line Interface

```bash
# Basic usage
python translator.py twitch.tv/forsen

# With custom settings
python translator.py twitch.tv/forsen --model medium --language english --interval 3

# Using faster-whisper for better performance
python translator.py twitch.tv/forsen --use_faster_whisper --faster_whisper_device cuda
```

## ⚙️ Configuration Options

### Model Selection

**Engine Comparison:**
| Feature | OpenAI Whisper | faster-whisper |
|---------|----------------|----------------|
| **Speed** | Standard | ~4x faster |
| **Memory** | Standard | ~50% less usage |
| **Accuracy** | Excellent | Identical |
| **Compatibility** | Broad | Requires CTranslate2 |

**Model Sizes (Both Engines):**
| Model | Size | Speed | Accuracy | VRAM Usage |
|-------|------|-------|----------|------------|
| `tiny` | 39 MB | Fastest | Good | ~1GB |
| `small` | 244 MB | Fast | Better | ~2GB |
| `medium` | 769 MB | Moderate | Great | ~5GB |
| `large` | 1550 MB | Slower | Best | ~10GB |

### Command Line Options

| Option | Default | Description |
|--------|---------|-------------|
| `--model` | `small` | Whisper model size (tiny, small, medium, large) |
| `--task` | `translate` | transcribe (original language) or translate (to English) |
| `--language` | `auto` | Source language (auto-detect or specific) |
| `--interval` | `5` | Processing interval in seconds |
| `--preferred_quality` | `audio_only` | Stream quality preference |
| `--max_reconnect_attempts` | `5` | Auto-reconnection attempts |
| `--reconnect_delay` | `10` | Delay between reconnection attempts |
| `--use_faster_whisper` | `False` | Use faster-whisper implementation |
| `--disable_vad` | `False` | Disable voice activity detection |

## 🔄 Auto-Reconnection

Stream Whisperer includes robust automatic reconnection to handle network issues:

### Features
- **Automatic Detection**: Connection failures detected within seconds
- **Smart Retry Logic**: Configurable attempts with exponential backoff
- **Manual Override**: Force reconnect button for immediate retry
- **Resource Efficient**: Models stay loaded between reconnections

### Configuration
```bash
# Enable auto-reconnection (default)
python translator.py twitch.tv/channel

# Custom settings
python translator.py twitch.tv/channel --max_reconnect_attempts 10 --reconnect_delay 5

# Disable if not needed
python translator.py twitch.tv/channel --disable_auto_reconnect
```

## 🚀 Performance Optimization

### Using faster-whisper (Recommended)

**faster-whisper provides dramatic performance improvements:**
- **🚀 4x faster inference** - Real-time transcription even on modest hardware
- **💾 50% less memory usage** - Run larger models on the same GPU
- **🎯 Identical accuracy** - Same quality as OpenAI Whisper
- **⚡ Better GPU utilization** - Optimized CUDA kernels

**How to Enable:**

1. **GUI Mode**: 
   - Open "Advanced Settings" tab
   - Select "faster-whisper" from the Engine dropdown
   - Choose your model - the GUI automatically detects available faster-whisper models
   
2. **Command Line**: 
   ```bash
   python translator.py twitch.tv/channel --use_faster_whisper
   ```

3. **Already Included**: faster-whisper is pre-installed with requirements

### GPU Acceleration

- **CUDA 12.1+**: Automatically detected and used
- **ROCm**: Supported through PyTorch
- **CPU Fallback**: Automatic if no GPU detected

### Memory Optimization

- **Switch to faster-whisper**: Instant 50% memory reduction
- **Use smaller models**: Start with 'small' for real-time performance
- **Enable VAD**: Process only speech segments to reduce load
- **Adjust intervals**: Longer intervals = less frequent processing

## 📤 Export Formats

The GUI supports multiple export formats:

- **TXT**: Plain text with timestamps
- **SRT**: Standard subtitle format for video editing
- **JSON**: Structured data with metadata
- **CSV**: Spreadsheet-compatible format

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

You can use custom Whisper models:

```bash
# With faster-whisper
python translator.py URL --use_faster_whisper --faster_whisper_model_path /path/to/model

# With custom OpenAI Whisper checkpoint
python translator.py URL --model /path/to/checkpoint.pt
```

## 🐛 Troubleshooting

### Common Issues

**"FFmpeg not found"**
- Install FFmpeg and add to system PATH
- Restart terminal/command prompt after installation

**"CUDA out of memory"**
- **Switch to faster-whisper**: Uses 50% less VRAM
- **Use smaller model**: Try 'small' or 'tiny'
- **Close other applications**: Free up GPU memory
- **Enable VAD**: Reduce processing load

**"Connection failed"**
- Check internet connectivity
- Verify stream URL is correct and live
- Try different quality settings

**GUI won't start**
- Ensure PySide6 is installed: `pip install PySide6`
- Check Python version is 3.8+
- Run `python install_gui.py` for full setup

### Getting Help

1. Check the built-in troubleshooting in the GUI
2. Review logs in the status panel
3. Run `python debug_device_detection.py` for system diagnostics

## 📝 License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

## 🙏 Acknowledgments

- [OpenAI Whisper](https://github.com/openai/whisper) - Core transcription engine
- [faster-whisper](https://github.com/guillaumekln/faster-whisper) - Performance optimizations
- [Streamlink](https://github.com/streamlink/streamlink) - Stream extraction
- [Silero VAD](https://github.com/snakers4/silero-vad) - Voice activity detection
- [audioWhisper](https://github.com/Awexander/audioWhisper) - Original inspiration

## 🔗 Links

- **Documentation**: See included markdown files for detailed guides
- **Issues**: Report bugs and request features on GitHub
- **Discussions**: Community support and feature discussions

---

**Ready to transcribe the world? Start with Stream Whisperer! 🌍🎙️**