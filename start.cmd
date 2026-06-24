@echo off
setlocal
cd /d "%~dp0"

set "PYTHON_CMD="
py -3 --version >nul 2>nul
if %errorlevel%==0 set "PYTHON_CMD=py -3"

if not defined PYTHON_CMD (
    python --version >nul 2>nul
    if %errorlevel%==0 set "PYTHON_CMD=python"
)

if not defined PYTHON_CMD (
    echo.
    echo Python is not installed or is not available in PATH.
    echo Install Python 3.11 or newer from:
    echo https://www.python.org/downloads/windows/
    echo.
    echo During installation, enable: Add Python to PATH
    echo.
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo Preparing the application for the first time...
    call %PYTHON_CMD% -m venv .venv
    if errorlevel 1 goto :failed

    call ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 goto :failed
)

echo.
echo Starting Midad at http://127.0.0.1:5000
start "" "http://127.0.0.1:5000"
call ".venv\Scripts\python.exe" run.py
exit /b %errorlevel%

:failed
echo.
echo Application setup failed. Review the message above.
pause
exit /b 1
