@echo off
setlocal EnableExtensions EnableDelayedExpansion
title JARVIS v2.0.0 - Windows Build
rem ============================================================================
rem  JARVIS AI Desktop Assistant v2.0.0  (publisher: ClickLytics)
rem  One-click Windows build: Python backend (PyInstaller) + frontend (Vite)
rem  + Electron/NSIS installer (electron-builder) -> dist\JARVIS-Setup.exe
rem
rem  Requirements on this PC:
rem    - Python 3.12 (64-bit) on PATH, or the "py" launcher with 3.12 installed
rem    - Node.js 20 or newer (with npm) on PATH
rem    - Internet access for pip / npm downloads on first build
rem  Run this file from the project root (double-click works). No admin needed.
rem  Exit codes: 0 ok, 1 missing tool, 2 backend build, 3 frontend,
rem              4 installer, 5 smoke check, 6 checksums
rem ============================================================================

cd /d "%~dp0"
set "ROOT=%CD%"
set "VENV=%ROOT%\.venv-build"
set "BACKEND_DIST=%ROOT%\backend-dist"
set "DIST=%ROOT%\dist"

echo.
echo ============================================================
echo   JARVIS v2.0.0 - Building JARVIS-Setup.exe
echo   Project: %ROOT%
echo ============================================================
echo.

rem ---------------------------------------------------------------------------
echo [1/8] Checking Python 3.12 and Node.js...
set "PY_CMD="
py -3.12 --version >nul 2>&1 && set "PY_CMD=py -3.12"
if not defined PY_CMD (
  python --version 2>nul | findstr /R "3\.12\." >nul && set "PY_CMD=python"
)
if not defined PY_CMD (
  echo [ERROR] Python 3.12 was not found.
  echo         Install 64-bit Python 3.12 from https://www.python.org/downloads/
  echo         and tick "Add python.exe to PATH", then run this file again.
  exit /b 1
)
for /f "delims=" %%V in ('%PY_CMD% --version 2^>^&1') do echo       Found %%V  ^(%PY_CMD%^)

where node >nul 2>&1 || (
  echo [ERROR] Node.js was not found on PATH.
  echo         Install Node.js 20 LTS or newer from https://nodejs.org/ then retry.
  exit /b 1
)
where npm >nul 2>&1 || (
  echo [ERROR] npm was not found on PATH. Reinstall Node.js 20 LTS or newer.
  exit /b 1
)
for /f "delims=" %%V in ('node --version') do echo       Found Node %%V
for /f "delims=" %%V in ('npm --version') do echo       Found npm %%V

rem ---------------------------------------------------------------------------
echo.
echo [2/8] Creating build virtual environment (.venv-build)...
if not exist "%VENV%\Scripts\python.exe" (
  %PY_CMD% -m venv "%VENV%" || (
    echo [ERROR] Could not create the virtual environment.
    exit /b 2
  )
) else (
  echo       Reusing existing .venv-build
)
set "VPY=%VENV%\Scripts\python.exe"
"%VPY%" -m pip install --upgrade pip || (
  echo [ERROR] pip upgrade failed. Check your internet connection.
  exit /b 2
)

rem ---------------------------------------------------------------------------
echo.
echo [3/8] Installing backend dependencies + PyInstaller...
if not exist "%ROOT%\backend\requirements.txt" (
  echo [ERROR] backend\requirements.txt is missing. Is this the project root?
  exit /b 2
)
"%VPY%" -m pip install -r "%ROOT%\backend\requirements.txt" pyinstaller || (
  echo [ERROR] Backend dependency install failed.
  echo         Optional heavy packages ^(mediapipe, faster-whisper, etc.^) may need
  echo         a 64-bit Python 3.12 and an up-to-date pip. See the log above.
  exit /b 2
)

rem ---------------------------------------------------------------------------
echo.
echo [4/8] Building backend with PyInstaller -^> backend-dist\JARVIS-Backend\
if exist "%BACKEND_DIST%\JARVIS-Backend" rmdir /s /q "%BACKEND_DIST%\JARVIS-Backend"
if not exist "%BACKEND_DIST%" mkdir "%BACKEND_DIST%"
"%VPY%" -m PyInstaller --noconfirm --clean ^
  --distpath "%BACKEND_DIST%" ^
  --workpath "%ROOT%\build\pyinstaller" ^
  "%ROOT%\backend\jarvis-backend.spec" || (
  echo [ERROR] PyInstaller backend build failed. See the log above.
  exit /b 2
)
if not exist "%BACKEND_DIST%\JARVIS-Backend\JARVIS-Backend.exe" (
  echo [ERROR] Expected backend-dist\JARVIS-Backend\JARVIS-Backend.exe was not produced.
  exit /b 2
)
echo       Backend OK: backend-dist\JARVIS-Backend\JARVIS-Backend.exe

rem ---------------------------------------------------------------------------
echo.
echo [5/8] Smoke-checking the backend executable...
rem --help should print usage and exit 0 without starting the server.
"%BACKEND_DIST%\JARVIS-Backend\JARVIS-Backend.exe" --help > "%TEMP%\jarvis-backend-help.txt" 2>&1
if errorlevel 1 (
  echo [WARN] Backend --help returned an error. Output:
  type "%TEMP%\jarvis-backend-help.txt"
  echo [ERROR] Backend smoke check failed; not packaging a broken backend.
  exit /b 5
)
echo       Backend --help OK.

rem ---------------------------------------------------------------------------
echo.
echo [6/8] Installing root + frontend dependencies and building the frontend...
if exist "%ROOT%\package-lock.json" (
  call npm ci || (
    echo [ERROR] npm ci ^(root^) failed.
    exit /b 3
  )
) else (
  call npm install || (
    echo [ERROR] npm install ^(root^) failed.
    exit /b 3
  )
)
if exist "%ROOT%\frontend\package.json" (
  pushd "%ROOT%\frontend"
  if exist "package-lock.json" (
    call npm ci || ( popd & echo [ERROR] npm ci ^(frontend^) failed. & exit /b 3 )
  ) else (
    call npm install || ( popd & echo [ERROR] npm install ^(frontend^) failed. & exit /b 3 )
  )
  call npm run build || ( popd & echo [ERROR] Frontend build failed. & exit /b 3 )
  popd
) else (
  rem Single-package layout fallback: frontend build script lives at root.
  call npm run build || (
    echo [ERROR] Frontend build ^(root "npm run build"^) failed.
    exit /b 3
  )
)
echo       Frontend OK.

rem ---------------------------------------------------------------------------
echo.
echo [7/8] Packaging Electron app + NSIS installer -^> dist\JARVIS-Setup.exe
rem Unsigned build: stop electron-builder hunting for a signing certificate.
set "CSC_IDENTITY_AUTO_DISCOVERY=false"
call npx electron-builder --win nsis --publish never || (
  echo [ERROR] electron-builder failed. See the log above.
  echo         Common cause: backend-dist\JARVIS-Backend missing ^(step 4^) or
  echo         antivirus locking files in dist\. Close JARVIS and retry.
  exit /b 4
)
rem electron-builder output dir is configured in package.json (currently
rem "release\"); normalise the deliverable into dist\ either way.
if not exist "%DIST%" mkdir "%DIST%"
if exist "%ROOT%\release\JARVIS-Setup.exe" copy /y "%ROOT%\release\JARVIS-Setup.exe" "%DIST%\JARVIS-Setup.exe" >nul
if not exist "%DIST%\JARVIS-Setup.exe" (
  echo [ERROR] JARVIS-Setup.exe was not produced. Checked dist\ and release\:
  dir /b "%DIST%" 2>nul
  dir /b "%ROOT%\release" 2>nul
  exit /b 4
)
echo       Installer OK: dist\JARVIS-Setup.exe

rem ---------------------------------------------------------------------------
echo.
echo [8/8] Writing SHA-256 checksums -^> dist\SHA256SUMS.txt
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$files = @('dist\JARVIS-Setup.exe','backend-dist\JARVIS-Backend\JARVIS-Backend.exe');" ^
  "$lines = foreach ($f in $files) { if (Test-Path $f) { $h = (Get-FileHash -Algorithm SHA256 $f).Hash.ToLower(); \"$h  $f\" } };" ^
  "Set-Content -Encoding ascii 'dist\SHA256SUMS.txt' $lines" || (
  echo [ERROR] Could not write dist\SHA256SUMS.txt
  exit /b 6
)
type "%DIST%\SHA256SUMS.txt"

echo.
echo ============================================================
echo   BUILD COMPLETE
echo     Installer : dist\JARVIS-Setup.exe
echo     Checksums : dist\SHA256SUMS.txt
echo   Note: the installer is unsigned, so Windows SmartScreen
echo   will warn on first run. See installer\README.md.
echo ============================================================
echo.
endlocal
exit /b 0
