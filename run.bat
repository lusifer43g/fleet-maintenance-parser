@echo off
REM ============================================================
REM KCCL Maintenance Chat Parser - Launcher
REM Just double-click this file to run.
REM ============================================================
title KCCL Maintenance Chat Parser
cd /d "%~dp0"

echo.
echo Checking Python installation...
python --version >nul 2>&1
if errorlevel 1 (
    echo.
    echo [ERROR] Python is not installed or not in PATH.
    echo.
    echo Please:
    echo   1. Go to https://python.org/downloads
    echo   2. Download and install Python 3.10 or newer
    echo   3. IMPORTANT: Tick "Add Python to PATH" during install
    echo   4. Restart and run this .bat again
    echo.
    pause
    exit /b 1
)

echo.
echo Installing required Python packages (only takes time on first run)...
python -m pip install --quiet --upgrade pip
python -m pip install --quiet pandas openpyxl
if errorlevel 1 (
    echo.
    echo [ERROR] Failed to install required packages.
    echo Check your internet connection and try again.
    pause
    exit /b 1
)

echo.
echo ============================================================
echo Running parser...
echo ============================================================
python "scripts\parser.py"
set EXITCODE=%errorlevel%

echo.
echo ============================================================
if %EXITCODE%==0 (
    echo Finished. Output is in the 'output' folder.
) else (
    echo Parser ended with errors. Check the messages above.
)
echo ============================================================
echo.
pause
