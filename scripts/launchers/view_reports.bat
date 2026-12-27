@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Please run start_detector.bat first to initialize the environment.
    pause
    exit /b 1
)

start "" http://127.0.0.1:8080
".venv\Scripts\python.exe" scripts\serve_web.py --output-dir reports --port 8080
pause
