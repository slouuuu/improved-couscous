@echo off
cd /d "%~dp0"
title Now Playing
if exist .git (where git >nul 2>nul && git pull -q --ff-only)
where py >nul 2>nul || (echo Python is missing. Install it from python.org, then run this again. & pause & exit /b 1)
fc requirements.txt .venv\ready.txt >nul 2>nul || (
  echo Installing what it needs, this can take a minute...
  py -3 -m venv .venv || (pause & exit /b 1)
  .venv\Scripts\python -m pip install -q -r requirements.txt || (pause & exit /b 1)
  copy /y requirements.txt .venv\ready.txt >nul
)
.venv\Scripts\python server.py --listen mic
pause
