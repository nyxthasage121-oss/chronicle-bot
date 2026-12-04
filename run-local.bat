@echo off
REM Double-click to run Chargen on your own PC. Test logins only - no Discord needed.
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (
  echo Python was not found. Install Python 3.11 or newer from https://www.python.org/downloads/
  echo and tick "Add Python to PATH" in the installer, then double-click this file again.
  pause
  exit /b 1
)
if not exist .venv (
  echo Setting up for the first time - this takes a minute...
  python -m venv .venv
)
call .venv\Scripts\activate.bat
python -m pip install -q -r requirements.txt
if errorlevel 1 (
  echo Installing the packages failed - see the message above.
  pause
  exit /b 1
)
set CHARGEN_DEV_LOGIN=1
REM Fill in a sample chronicle the first time (does nothing once it's there).
python -m chargen.seed
echo.
echo Starting. When you see "Uvicorn running", open:  http://localhost:8000/_dev/login
echo Keep this window open while you use the site. Close it to stop.
echo.
start "" http://localhost:8000/_dev/login
python -m uvicorn chargen.main:app --port 8000
pause
