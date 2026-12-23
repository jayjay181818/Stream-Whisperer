#!/bin/bash

# Stream Whisperer GUI - Startup Script
# This script handles virtual environment activation and launches the GUI application

echo "🚀 Starting Stream Whisperer GUI..."
echo "=================================="

# Get the directory where this script is located
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

echo "📁 Working directory: $SCRIPT_DIR"

# Check if virtual environment exists
if [ ! -d ".venv" ]; then
    echo "❌ Virtual environment not found at .venv"
    echo "Please run the setup first:"
    echo "  python -m venv .venv"
    echo "  source .venv/bin/activate"
    echo "  pip install -r requirements-gui.txt"
    exit 1
fi

echo "🐍 Activating virtual environment..."
source .venv/bin/activate

# Check if activation was successful
if [ -z "$VIRTUAL_ENV" ]; then
    echo "❌ Failed to activate virtual environment"
    exit 1
fi

echo "✅ Virtual environment activated: $VIRTUAL_ENV"

# Check if PySide6 is installed
echo "🔍 Checking dependencies..."
python -c "import PySide6" 2>/dev/null
if [ $? -ne 0 ]; then
    echo "❌ PySide6 not found. Installing dependencies..."
    pip install -r requirements-gui.txt
    if [ $? -ne 0 ]; then
        echo "❌ Failed to install dependencies"
        exit 1
    fi
    echo "✅ Dependencies installed successfully"
else
    echo "✅ PySide6 found"
fi

# Quick PyTorch check
python -c "import torch" 2>/dev/null
if [ $? -ne 0 ]; then
    echo "❌ PyTorch not found in this environment."
    echo "   Run: python install_gui.py"
    echo "   Then re-run this launcher."
    exit 1
else
    PYTORCH_INFO=$(python -c "import torch; print(f'✅ PyTorch {torch.__version__} | CUDA available: {torch.cuda.is_available()}')")
    echo "$PYTORCH_INFO"
fi

# Check if GUI script exists
if [ ! -f "gui_translator.py" ]; then
    echo "❌ GUI application not found: gui_translator.py"
    exit 1
fi

echo "🖥️  Launching Stream Whisperer GUI..."
echo ""
echo "💡 Usage Tips:"
echo "   • Enter stream URLs like: https://twitch.tv/channel"
echo "   • Select model size (small recommended for real-time)"
echo "   • Choose language or leave as 'auto'"
echo "   • Click Connect to start transcription"
echo "   • Use Export to save transcripts in various formats"
echo ""
echo "🔧 System Check:"
echo "   • Python: $(python --version)"
echo "   • Virtual Env: $(basename "$VIRTUAL_ENV")"
echo "   • Working Dir: $(pwd)"
echo ""
echo "=================================="
echo "Starting application..."

# Launch the GUI application
python gui_translator.py

# Check exit status
EXIT_CODE=$?
if [ $EXIT_CODE -ne 0 ]; then
    echo ""
    echo "❌ Application exited with error code: $EXIT_CODE"
    echo ""
    echo "🔧 Troubleshooting:"
    echo "   1. Check if all dependencies are installed:"
    echo "      python install_gui.py"
    echo ""
    echo "   2. Test components individually:"
    echo "      python test_minimal_gui.py"
    echo ""
    echo "   3. Re-run the installer:"
    echo "      python install_gui.py"
    echo ""
else
    echo ""
    echo "✅ Application closed successfully"
fi

echo "=================================="
echo "🏁 Stream Whisperer GUI session ended"