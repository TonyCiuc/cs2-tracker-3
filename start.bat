@echo off
title CS2 Skin Tracker
color 0A

echo.
echo  ================================================
echo   CS2 Skin Tracker - Starting...
echo  ================================================
echo.

:: Check Python is installed
python --version >nul 2>&1
if errorlevel 1 (
    echo  ERROR: Python not found.
    echo  Download it from https://python.org - tick "Add to PATH" during install.
    echo.
    pause
    exit /b 1
)

:: Change to the folder this script lives in
cd /d "%~dp0"

echo  Starting server on http://localhost:5000
echo  Opening browser in 3 seconds...
echo  Press Ctrl+C in this window to stop the server.
echo.

:: Open browser after 3 second delay (runs in background)
start "" cmd /c "timeout /t 3 /nobreak >nul && start http://localhost:5000"

:: Start the server (blocking - keeps window open)
python app\server.py

echo.
echo  Server stopped.
pause
