@echo off
setlocal
python -c "import sys, tkinter; sys.exit(sys.version_info < (3, 10))" >nul 2>nul
if not errorlevel 1 (
    python -c "from pathlib import Path; import subprocess, sys; subprocess.Popen([str(Path(sys.executable).with_name('pythonw.exe')), *sys.argv[1:]])" "%~dp0launcher.pyw" %*
    exit /b
)
py -3 -c "import sys, tkinter; sys.exit(sys.version_info < (3, 10))" >nul 2>nul
if not errorlevel 1 (
    start "" pyw.exe -3 "%~dp0launcher.pyw" %*
    exit /b
)
echo One Tap requires Python 3.10 or later with Tkinter. Install Python for Windows and try again.
pause
