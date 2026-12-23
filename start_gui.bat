@echo off
REM Stream Whisperer GUI - Windows Startup Script
REM This script handles virtual environment activation and launches the GUI application

echo 🚀 Starting Stream Whisperer GUI...
echo ==================================

REM Get the directory where this script is located
cd /d "%~dp0"

echo 📁 Working directory: %CD%

REM Check if virtual environment exists
if not exist ".venv" (
    echo ❌ Virtual environment not found at .venv
    echo Please run the setup first:
    echo   python -m venv .venv
    echo   .venv\Scripts\activate
    echo   pip install -r requirements-gui.txt
    pause
    exit /b 1
)

echo 🐍 Activating virtual environment...
call .venv\Scripts\activate.bat

REM Check if GUI script exists
if not exist "gui_translator.py" (
    echo ❌ GUI application not found: gui_translator.py
    pause
    exit /b 1
)

echo 🔍 Checking dependencies...
python -c "import PySide6" >nul 2>&1
if errorlevel 1 (
    echo ❌ PySide6 not found. Installing dependencies...
    pip install -r requirements-gui.txt
    if errorlevel 1 (
        echo ❌ Failed to install dependencies
        pause
        exit /b 1
    )
    echo ✅ Dependencies installed successfully
) else (
    echo ✅ PySide6 found
)

REM Quick PyTorch check (advises to run installer if missing)
python -c "import torch" >nul 2>&1
if errorlevel 1 (
    echo ❌ PyTorch not found in this environment.
    echo    Run: python install_gui.py
    echo    Then relaunch this script.
    pause
    exit /b 1
) else (
    for /f "usebackq tokens=*" %%i in (`python -c "import torch;print(f'✅ PyTorch {torch.__version__} | CUDA available: {torch.cuda.is_available()}')"`) do set TORCH_INFO=%%i
    echo %TORCH_INFO%
)

echo 🖥️  Launching Stream Whisperer GUI...
echo.
echo 💡 Usage Tips:
echo    • Enter stream URLs like: https://twitch.tv/channel
echo    • Select model size (small recommended for real-time)
echo    • Choose language or leave as 'auto'
echo    • Click Connect to start transcription
echo    • Use Export to save transcripts in various formats
echo.
echo 🔧 System Check:
python --version
echo    • Working Dir: %CD%
echo.
echo ==================================
echo Starting application...

REM Launch the GUI application
python gui_translator.py

REM Check exit status
if errorlevel 1 (
    echo.
    echo ❌ Application exited with error
    echo.
    echo 🔧 Troubleshooting:
    echo    1. Check if all dependencies are installed:
    echo       python install_gui.py
    echo.
    echo    2. Test components individually:
    echo       python test_minimal_gui.py
    echo.
    echo    3. Re-run the installer:
    echo       python install_gui.py
    echo.
) else (
    echo.
    echo ✅ Application closed successfully
)

echo ==================================
echo 🏁 Stream Whisperer GUI session ended
pause