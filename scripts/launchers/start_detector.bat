@echo off
setlocal EnableDelayedExpansion
cd /d "%~dp0"
title Road Pothole Detector

:: 1. Find a real Python installation (avoiding Windows Store stub)
set "PY_CMD="
for %%P in ("py -3.12" "py -3.11" "py -3.10" "py -3.13" "py -3" "python") do (
    %%~P -c "import sys; assert sys.version_info >= (3, 10)" >nul 2>&1
    if not errorlevel 1 (
        set "PY_CMD=%%~P"
        goto :found_python
    )
)

echo.
echo ============================================================
echo  First-Time Setup: Installing Python 3.12 automatically...
echo  (If Windows asks for permission, please click YES)
echo ============================================================
echo.
winget install -e --id Python.Python.3.12 --accept-source-agreements --accept-package-agreements
if errorlevel 1 (
    echo.
    echo Automatic Python install did not finish.
    echo Please download and install Python 3.12 from:
    echo   https://www.python.org/downloads/
    echo IMPORTANT: Check the box "Add python.exe to PATH" during install!
    start "" https://www.python.org/downloads/
    pause
    exit /b 1
)

for %%P in ("py -3.12" "py -3" "python") do (
    %%~P -c "import sys; assert sys.version_info >= (3, 10)" >nul 2>&1
    if not errorlevel 1 (
        set "PY_CMD=%%~P"
        goto :found_python
    )
)
if exist "%LocalAppData%\Programs\Python\Python312\python.exe" (
    set "PY_CMD="%LocalAppData%\Programs\Python\Python312\python.exe""
    goto :found_python
)

echo Please close this window and double-click start_detector.bat one more time.
pause
exit /b 1

:found_python
if not exist ".venv\Scripts\python.exe" (
    echo.
    echo ============================================================
    echo  First-Time Setup: Preparing Pothole Detector (takes ~1 min)
    echo  Make sure your PC has internet right now.
    echo ============================================================
    echo.
    %PY_CMD% -m venv .venv
    if errorlevel 1 (
        echo ERROR: Could not create runtime environment.
        pause
        exit /b 1
    )
    ".venv\Scripts\python.exe" -m pip install --upgrade pip >nul 2>&1
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 (
        echo ERROR: Package install failed. Connect to internet and try again.
        rmdir /s /q .venv >nul 2>&1
        pause
        exit /b 1
    )

    :: Create friendly Desktop shortcuts automatically
    powershell -NoProfile -ExecutionPolicy Bypass -Command "$ws = New-Object -ComObject WScript.Shell; $d = [Environment]::GetFolderPath('Desktop'); $s1 = $ws.CreateShortcut((Join-Path $d 'Road Pothole Detector.lnk')); $s1.TargetPath = '%~dp0start_detector.bat'; $s1.WorkingDirectory = '%~dp0'; $s1.Save(); $s2 = $ws.CreateShortcut((Join-Path $d 'View Pothole Reports.lnk')); $s2.TargetPath = '%~dp0view_reports.bat'; $s2.WorkingDirectory = '%~dp0'; $s2.Save()" >nul 2>&1
    echo.
    echo Setup complete! Shortcuts added to your Desktop.
)

echo.
echo ============================================================
echo  Road Pothole Detector is Starting...
echo  1. Connect Windows Wi-Fi to: ESP32-POTHOLE-CAM
echo  2. Your browser will open http://127.0.0.1:8080 automatically
echo  3. Click "Finish & Save Report" on the webpage when done!
echo ============================================================
echo.

:: Open browser after 2 seconds in background, then start detector
start "" cmd /c "timeout /t 2 /nobreak >nul && start http://127.0.0.1:8080"
".venv\Scripts\python.exe" scripts\run_live.py --source http://192.168.4.1:81/stream --backend onnx_yolo --model models\pothole_yolov8n.onnx --gps-mode esp32 --web-port 8080
echo.
echo Detector stopped. Your reports are saved in the "reports" folder!
pause
