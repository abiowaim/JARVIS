# J.A.R.V.I.S. — AI Desktop Assistant

**Version 2.0.0 · Publisher: ClickLytics · Windows**

JARVIS is a local-first AI desktop assistant for Windows with a holographic
Electron interface, voice and hand-gesture control, system telemetry, memory
and reminders, and a local large language model served by
[Ollama](https://ollama.com) (default model: **`qwen3.5:4b`**). It is designed
to run on your own PC: your notes, reminders, configuration and conversation
stay on your machine unless you explicitly enable a feature that needs the
network (such as weather or downloading a model).

> **Honest build status:** the Windows installer `JARVIS-Setup.exe` is built
> on Windows — either on a Windows PC with `Build-JARVIS.cmd` or in GitHub
> Actions (`.github/workflows/build-windows.yml`). It cannot be produced on
> Linux/macOS without Wine, so no pre-built EXE is committed to this
> repository. The installer is currently **unsigned**, so Windows SmartScreen
> will warn on first run (see the User Guide). Everything else — backend,
> frontend, Electron shell, packaging scripts and docs — is in this repo.

## Features

- **Holographic UI** — arc-reactor core, live CPU/RAM/disk/network telemetry,
  system panels, chat console (Electron + React + TypeScript + Three.js).
- **Local AI chat** — talks to Ollama on your PC; default model `qwen3.5:4b`,
  switchable in Settings. First-run wizard helps install Ollama and pull the
  model.
- **Voice** — wake word ("Jarvis"), speech-to-text and spoken replies when the
  optional voice components are available; typed commands always work.
- **Hand gestures** — optional camera-based gesture control (MediaPipe);
  degrades gracefully when no camera/permission is available.
- **Commands & automation** — open apps/files/websites, media and volume
  control, screenshots, timers, weather, web search — with a permission switch
  and confirmation prompts for sensitive actions.
- **Memory & reminders** — JARVIS can remember facts you tell it and remind
  you later; stored locally in `%LOCALAPPDATA%\JARVIS`.
- **Privacy-first backend** — Python FastAPI service bound to loopback only,
  protected by a per-session token; no telemetry leaves the machine.

## Architecture

```
┌──────────────────────────────────────────────────────────────┐
│ Electron shell (electron/)                                   │
│  window, tray, auto-launch of backend, token hand-off        │
│   └─ React + TypeScript UI (frontend/, Vite, Three.js)       │
│        │  HTTP + WebSocket (127.0.0.1, session token)        │
│   ┌────▼─────────────────────────────────────────────────┐   │
│   │ Python FastAPI backend (backend/)                    │   │
│   │  command router · telemetry · memory · voice/vision  │   │
│   │  weather · diagnostics · config                      │   │
│   └────┬──────────────────────────────┬──────────────────┘   │
│        │ local HTTP                   │ optional network     │
│   Ollama (qwen3.5:4b)            Open-Meteo weather, model   │
│   on the same PC                 downloads (user-initiated)  │
└──────────────────────────────────────────────────────────────┘
```

Installed layout: program in `%LOCALAPPDATA%\Programs\JARVIS` (per-user, no
admin rights), user data in `%LOCALAPPDATA%\JARVIS`. The backend ships as a
PyInstaller onedir bundle in `resources\backend\` inside the app.

## Run in development

Prerequisites: **Python 3.12**, **Node.js 20+**, and (for AI chat)
[Ollama](https://ollama.com/download) with the model pulled:
`ollama pull qwen3.5:4b`.

```bat
:: 1. Backend dependencies (once)
py -3.12 -m venv .venv-build
.venv-build\Scripts\python -m pip install -r backend\requirements.txt

:: 2. Frontend + Electron dependencies (once)
npm install
cd frontend && npm install && cd ..

:: 3. Everything at once (backend + Vite + Electron, separate windows)
scripts\run-dev.cmd
```

Or run the parts individually:

```bat
scripts\run-backend.cmd        :: FastAPI backend only (loopback)
cd frontend && npm run dev     :: UI at http://localhost:5173
npm start                      :: Electron shell (electron .)
```

## Build the Windows installer

### Option A — on a Windows PC

1. Install Python 3.12 (64-bit, "Add to PATH") and Node.js 20+.
2. Double-click **`Build-JARVIS.cmd`** in the project root.
3. Collect **`dist\JARVIS-Setup.exe`** and `dist\SHA256SUMS.txt`.

The script checks tools, creates `.venv-build`, installs dependencies, builds
the backend with PyInstaller (`backend/jarvis-backend.spec` →
`backend-dist/JARVIS-Backend/`), smoke-checks it, builds the frontend, runs
`electron-builder --win nsis`, and writes SHA-256 checksums. It exits non-zero
with a clear message if any step fails.

### Option B — GitHub Actions (no Windows PC needed)

1. Push this repository to GitHub.
2. Open **Actions → Build Windows Installer → Run workflow**.
3. Download the **`JARVIS-Setup`** artifact (`JARVIS-Setup.exe` +
   `SHA256SUMS.txt`). Pushing a `v*` tag also attaches both files to a
   GitHub Release.

## First run

1. Run `JARVIS-Setup.exe`. SmartScreen may warn because the installer is
   unsigned — choose **More info → Run anyway** if you trust the source
   (verify the SHA-256 when published).
2. Follow the first-run wizard: it checks for Ollama, offers to open the
   Ollama download page if missing, and pulls `qwen3.5:4b` (a few GB —
   needs internet and disk space; you can skip and do it later in Settings).
3. Grant microphone/camera permission only if you want voice/gestures.
   Everything else works without them.
4. Say **"Jarvis"** or type a command, e.g. *"open Notepad"*, *"what's the
   weather?"*, *"remind me in 10 minutes to stretch"*.

## Privacy

- Backend binds to `127.0.0.1` only and requires a session token generated at
  launch; other devices on your network cannot reach it.
- Config, memory, reminders and logs live in `%LOCALAPPDATA%\JARVIS`.
- Network use is limited to features you invoke: Ollama model downloads,
  weather (Open-Meteo), web search/opening sites you ask for, and update
  checks if enabled. No analytics or advertising trackers.
- Automation (opening apps/files, system actions) is behind a permission
  setting, and destructive actions ask for confirmation first.

## Documentation

- **User Guide** — `documentation/JARVIS-User-Guide.md` (PDF:
  `documentation/JARVIS-User-Guide.pdf`)
- **Developer Guide** — `documentation/JARVIS-Developer-Guide.md`
- **Installer notes** — `installer/README.md`
- **Third-party licenses** — `THIRD-PARTY-NOTICES.txt`

## Repository layout

```
Build-JARVIS.cmd                  one-click Windows build
.github/workflows/                CI build of JARVIS-Setup.exe
backend/                          Python FastAPI backend + PyInstaller spec
frontend/                         React + TypeScript UI (Vite)
electron/                         Electron main process / shell
installer/                        NSIS license + branding asset notes
scripts/                          dev launchers + PDF generator
documentation/                    user & developer guides
THIRD-PARTY-NOTICES.txt           open-source attributions
```

JARVIS is an independent product by ClickLytics and is not affiliated with or
endorsed by Marvel or Disney.
