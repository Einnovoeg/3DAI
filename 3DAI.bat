@echo off
rem Double-click to open 3DAI as a desktop app on Windows.
cd /d "%~dp0"
if not exist "app\env\Scripts\python.exe" (
  echo 3DAI is not installed yet.
  echo Install it with Pinokio, or run:
  echo   cd app ^&^& python -m venv env ^&^& env\Scripts\python -m pip install -r requirements.txt
  pause
  exit /b 1
)
"app\env\Scripts\python.exe" "app\desktop.py"
if errorlevel 1 pause
