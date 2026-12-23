# Stream Whisperer GUI - Startup Scripts

Quick and easy ways to launch the Stream Whisperer GUI application.

## 🚀 Available Startup Options

### Option 1: Shell Script (macOS/Linux) - **RECOMMENDED**
```bash
./start_gui.sh
```

### Option 2: Python Script (Cross-Platform)
```bash
python start_gui.py
```

### Option 3: Windows Batch File
```cmd
start_gui.bat
```

### Option 4: Manual Launch
```bash
source .venv/bin/activate
python gui_translator.py
```

## ✨ What the Startup Scripts Do

1. **🔍 Check Environment**
   - Verify virtual environment exists
   - Check working directory

2. **🐍 Activate Virtual Environment**
   - Automatically activate `.venv`
   - Verify activation successful

3. **📦 Install Dependencies**
   - Check if PySide6 and other dependencies are installed
   - Auto-install if missing using `requirements-gui.txt`

4. **🖥️ Launch GUI**
   - Start the Stream Whisperer application
   - Show helpful usage tips
   - Display system information

5. **🔧 Handle Errors**
   - Provide troubleshooting tips if launch fails
   - Show exit status and error information

## 📋 What You'll See

```
🚀 Starting Stream Whisperer GUI...
==================================
📁 Working directory: /path/to/stream-whisperer
🐍 Activating virtual environment...
✅ Virtual environment activated
🔍 Checking dependencies...
✅ Dependencies already installed
🖥️ Launching Stream Whisperer GUI...

💡 Usage Tips:
   • Enter stream URLs like: https://twitch.tv/channel
   • Select model size (small recommended for real-time)
   • Choose language or leave as 'auto'
   • Click Connect to start transcription
   • Use Export to save transcripts in various formats

🔧 System Check:
   • Python: Python 3.12.8
   • Working Dir: /path/to/stream-whisperer

==================================
Starting application...
```

## 🛠️ Troubleshooting

If the startup script fails, it will show you helpful commands:

```
🔧 Troubleshooting:
   1. Check if all dependencies are installed:
      python install_gui.py

   2. Test components individually:
      python test_minimal_gui.py

   3. Re-run the installer:
      python install_gui.py
```

## 🎯 First Time Setup

If you haven't set up the project yet:

1. **Create virtual environment:**
   ```bash
   python -m venv .venv
   ```

2. **Run the startup script:**
   ```bash
   ./start_gui.sh
   ```
   
   The script will automatically install dependencies and launch the app!

## 💡 Pro Tips

- **Bookmark the startup script** for quick access
- **Use the shell script** (`start_gui.sh`) for the best experience on macOS/Linux
- **Pin to taskbar/dock** for even easier access
- The scripts handle all the technical details - just run and use!