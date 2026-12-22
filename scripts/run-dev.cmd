@echo off
setlocal EnableExtensions
title JARVIS Dev Launcher
rem ============================================================================
rem  JARVIS v2.0.0 development launcher (Windows).
rem  Starts, in separate windows:
rem    1. Python FastAPI backend   (scripts\run-backend.cmd)
rem    2. Vite frontend dev server (frontend\, http://localhost:5173)
rem    3. Electron shell           (after a short delay, if available)
rem  Close each window (or Ctrl+C in it) to stop that part.
rem  First time? Run:  pip install -r backend\requirements.txt
rem                    npm install   (root and frontend\)
rem ============================================================================

cd /d "%~dp0.."
set "ROOT=%CD%"

where node >nul 2>&1 || (
  echo [ERROR] Node.js was not found on PATH. Install Node 20+ from https://nodejs.org/
  exit /b 1
)

echo [1/3] Starting backend window...
start "JARVIS Backend (dev)" cmd /k ""%ROOT%\scripts\run-backend.cmd""

echo [2/3] Starting frontend dev server window...
if exist "%ROOT%\frontend\package.json" (
  start "JARVIS Frontend (dev)" cmd /k "cd /d "%ROOT%\frontend" && npm run dev"
) else (
  start "JARVIS Frontend (dev)" cmd /k "cd /d "%ROOT%" && npm run dev"
)

echo Waiting a few seconds for the dev servers...
timeout /t 5 /nobreak >nul

echo [3/3] Starting Electron shell (if configured)...
rem Prefer an explicit dev script; then "npm start" (electron .); then direct.
call npm run --silent electron:dev >nul 2>&1
if errorlevel 1 (
  if exist "%ROOT%\electron\main.js" (
    call npm start
  ) else if exist "%ROOT%\electron\main.ts" (
    echo [WARN] electron\main.ts found but no "electron:dev" script.
    echo        Build the Electron main process first, or open
    echo        http://localhost:5173 in your browser to use the UI.
  ) else (
    echo [WARN] No Electron entry point found yet.
    echo        Open http://localhost:5173 in your browser to use the UI.
  )
)

echo.
echo Dev launcher finished. Backend/frontend keep running in their windows.
endlocal
exit /b 0
