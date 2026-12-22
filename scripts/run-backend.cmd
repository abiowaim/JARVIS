@echo off
setlocal EnableExtensions
title JARVIS Backend (dev)
rem Run only the Python FastAPI backend for development.
rem Usage: scripts\run-backend.cmd [--help | extra backend args...]
rem Backend listens on loopback only; see backend\main.py for flags/port.

cd /d "%~dp0.."
set "ROOT=%CD%"

set "PY_CMD="
if exist "%ROOT%\.venv-build\Scripts\python.exe" set "PY_CMD=%ROOT%\.venv-build\Scripts\python.exe"
if not defined PY_CMD (
  py -3.12 --version >nul 2>&1 && set "PY_CMD=py -3.12"
)
if not defined PY_CMD (
  python --version >nul 2>&1 && set "PY_CMD=python"
)
if not defined PY_CMD (
  echo [ERROR] Python was not found. Install Python 3.12 from https://www.python.org/
  exit /b 1
)

echo Starting JARVIS backend with: %PY_CMD% backend\main.py %*
echo Press Ctrl+C to stop.
echo.
%PY_CMD% "%ROOT%\backend\main.py" %*
set "CODE=%ERRORLEVEL%"
echo.
echo Backend exited with code %CODE%.
endlocal & exit /b %CODE%
