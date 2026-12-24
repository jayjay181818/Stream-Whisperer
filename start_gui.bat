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
python -c "import PySide6, keyring" >nul 2>&1
if errorlevel 1 (
    echo ❌ Some packages are missing. Installing dependencies...
    pip install -r requirements-gui.txt
    if errorlevel 1 (
        echo ❌ Failed to install dependencies
        pause
        exit /b 1
    )
    echo ✅ Dependencies installed successfully
) else (
    echo ✅ Required packages found
)

REM Verify installation without loading PyTorch or initialising CUDA.
python -c "from importlib.metadata import version; print('PyTorch', version('torch'))" 2>nul
if not "%errorlevel%"=="0" (
    echo ❌ PyTorch not found in this environment.
    echo    Run: python install_gui.py
    echo    Then relaunch this script.
    pause
    exit /b 1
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

REM Check exit status, including native exceptions with negative exit codes.
set "SW_EXIT_CODE=%errorlevel%"
if not "%SW_EXIT_CODE%"=="0" (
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
exit /b %SW_EXIT_CODE%
