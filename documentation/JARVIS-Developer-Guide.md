# JARVIS Developer Guide

J.A.R.V.I.S. AI Desktop Assistant **v2.0.0** · Publisher: ClickLytics
Audience: developers building, extending, or packaging JARVIS.

## 1. Architecture

JARVIS is three cooperating processes on one Windows PC, plus an optional
local model server:

```
Electron shell (electron/main.js)
  - creates the window/tray, spawns and supervises the backend,
    reads JARVIS_PORT / JARVIS_TOKEN from backend stdout, hands the
    endpoint + token to the renderer over IPC/preload
  └─ Renderer: React + TypeScript (frontend/, built by Vite)
       holographic UI, Three.js arc-reactor/Earth, zustand store,
       Lucide icons, Fontsource fonts (Orbitron / JetBrains Mono / Inter)
       talks to the backend over HTTP + WebSocket on 127.0.0.1
  └─ Backend: Python 3.12 + FastAPI (backend/main.py, backend/jarvis/)
       command router, telemetry (psutil), memory/reminders/timers,
       weather (Open-Meteo), voice + vision pipelines, diagnostics
       binds 127.0.0.1 only, requires the per-launch session token
External (same PC): Ollama serving the chat model (default qwen3.5:4b)
External (network, user-invoked only): Open-Meteo weather, model downloads,
  web search / websites the user asks to open
```

Key properties:

- **Local-first.** No cloud account, no analytics. User data lives in
  `%LOCALAPPDATA%\JARVIS`; the program installs per-user to
  `%LOCALAPPDATA%\Programs\JARVIS`.
- **Backend is replaceable.** The renderer only knows the HTTP/WS contract
  below; the backend runs standalone for development
  (`scripts/run-backend.cmd`, `python backend/main.py --help`).
- **Graceful degradation.** Voice (wake word/STT/TTS) and vision (camera
  gestures) are optional dependencies. Missing packages, devices, or
  permissions disable those features with a status flag — never a crash.

Repository layout: `backend/` (Python), `frontend/` (React/TS), `electron/`
(shell), `installer/` (NSIS license/branding notes), `scripts/` (dev
launchers, PDF generator), `documentation/`, `Build-JARVIS.cmd`,
`.github/workflows/build-windows.yml`, `THIRD-PARTY-NOTICES.txt`.

## 2. Backend API

Base URL: `http://127.0.0.1:<port>` where the port is chosen at launch
(`--port 0` = free port) and announced on stdout as `JARVIS_PORT=<port>`
together with `JARVIS_TOKEN=<token>`. Every `/api/*` and `/ws` request must
present the token (header `Authorization: Bearer <token>` or the mechanism
implemented in `backend/jarvis/app.py`); `/health` is the unauthenticated
liveness probe used by the shell and smoke tests.

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Liveness + version; used by Electron and build smoke checks |
| GET | `/api/telemetry` | CPU, memory, disk, battery, network counters (psutil) |
| WS | `/ws` | Live event stream: telemetry ticks, command results, reminders, voice/vision state |
| POST | `/api/command` | Run a text command through the command router (see §3) |
| GET | `/api/config` | Current configuration (see §4) |
| PUT | `/api/config` | Validate + persist configuration updates |
| GET | `/api/ai/status` | Ollama reachability, configured model, installed models |
| POST | `/api/ai/chat` | Chat completion via Ollama (may invoke tools, §3) |
| POST | `/api/ai/pull` | Download a model via Ollama (progress over `/ws`) |
| GET | `/api/ai/tools` | Tool definitions exposed to the model |
| GET | `/api/weather` | Current weather + forecast for the configured location (Open-Meteo) |
| GET | `/api/weather/search` | Geocode a place name for weather settings |
| GET | `/api/apps` | Discoverable installed applications for "open …" commands |
| GET | `/api/timers` | Active timers/reminders |
| DELETE | `/api/timers/{item_id}` | Cancel a timer/reminder |
| GET | `/api/diagnostics` | Self-test report: versions, optional deps, devices, paths |
| GET | `/api/setup/status` | First-run state: Ollama present? model present? setup complete? |
| POST | `/api/setup/complete` | Mark first-run wizard complete (persist `setup_complete`) |
| GET | `/api/voice/status` | Wake word / STT / TTS availability and state |
| POST | `/api/voice/transcribe` | Speech-to-text for an uploaded audio clip |
| POST | `/api/voice/speak` | Text-to-speech synthesis |
| GET | `/api/vision/status` | Camera / gesture pipeline availability and state |
| POST | `/api/vision/start` | Start camera gesture recognition |
| POST | `/api/vision/stop` | Stop camera gesture recognition |
| POST | `/api/vision/classify` | Classify a single frame (gesture label + confidence) |

Memory (remembered facts/notes) and reminders are manipulated through the
command router and AI tools (`remember`, `remind me`, `notes`, `reminders`)
rather than dedicated REST resources, and persisted by the backend state
layer in the user-data directory. If you add REST memory endpoints, keep the
command/tool behaviour identical so voice, chat, and UI stay consistent.

Conventions: JSON in/out; errors return a structured body with a human-readable
message the UI can display verbatim; long operations (model pull) report
progress as `/ws` events; no endpoint may block the event loop on network or
device I/O — use `httpx` async calls and thread offloading for psutil/camera.

## 3. Command router and AI tools

`POST /api/command` and the AI chat path share one router
(`backend/jarvis/commands.py`):

1. **Deterministic intents first.** Pattern-matched commands run instantly
   without the model: open app/website, volume up/down/mute, play/pause,
   screenshot, weather, timer, reminder, remember/note, web search, system
   status, help, etc.
2. **Model fallback.** Anything unmatched goes to Ollama chat; the model may
   call the tools listed by `GET /api/ai/tools` (e.g. `open_app`,
   `open_website`, `search_web`, volume/media controls, memory, timers),
   which execute through the same handlers as deterministic intents.
3. **Safety gate.** Handlers that automate the desktop check
   `privacy.desktop_automation`; destructive or irreversible actions require
   an explicit confirmation round-trip in the UI before executing (see §6).

### Adding a tool / command

1. Implement the handler in `backend/jarvis/commands.py` (or a service module
   it calls): pure input → structured result `{ok, message, data?}`; never
   raise for expected failures — return `ok: false` with a user-facing reason.
2. Register the deterministic intent pattern (verbs/synonyms users will say)
   and, if the model should use it, the tool schema (name, description,
   JSON-schema parameters) so `/api/ai/tools` exposes it.
3. Classify its risk: read-only, automation (needs permission), or
   destructive (needs confirmation). Default to the stricter class.
4. Add/extend tests under `tests/` and a line in the User Guide command list.
5. If it needs an optional dependency, import it lazily inside the handler
   and degrade with a clear message when absent (§7).

### Adding a gesture

Gestures are classified in `backend/jarvis/vision.py` (MediaPipe hand
landmarks; current labels include `open_palm`, `fist`, `point`, `victory`,
`thumbs_up`, pinch). To add one: define the landmark rule/classifier, emit the
label with confidence over `/ws`, map it to an action in the frontend action
layer, gate it behind `camera.gestures_enabled`, and document it in the User
Guide gesture table. Keep classification on-device and discard frames after
classification — never persist camera images.

## 4. Configuration schema

Persisted as JSON in the user-data directory (`%LOCALAPPDATA%\JARVIS`),
read/written via `GET/PUT /api/config`, validated server-side. Shape:

```jsonc
{
  "user":       { "name": "", "address_form": "boss" },
  "ai":         { "model": "qwen3.5:4b", "ollama_url": "http://127.0.0.1:11434",
                  "allow_model_download": true, "temperature": 0.7 },
  "voice":      { "enabled": true, "wake_word": "jarvis",
                  "wake_word_enabled": true, "stt_model": "...",
                  "tts_voice": "...", "tts_model_path": "", "language": "en" },
  "camera":     { "enabled": false, "device_index": 0,
                  "gestures_enabled": false },
  "appearance": { "theme": "dark", "accent": "cyan", "animations": true },
  "privacy":    { "desktop_automation": false, "camera_permission": false,
                  "microphone_permission": false, "telemetry_local_only": true },
  "weather":    { "location": "", "latitude": null, "longitude": null,
                  "units": "metric" },
  "setup_complete": false
}
```

Rules: unknown keys are ignored, missing keys fall back to defaults, invalid
values are rejected with a message (never silently persisted), and permission
flags default to **off** — the wizard/settings UI is the only place they turn
on. Secrets do not belong in config; the session token is generated per launch
and never written to disk or logs.

## 5. Packaging pipeline

The installer is Windows-only. There is no Linux/macOS cross-build (no Wine),
and no pre-built EXE is committed — an EXE produced anywhere else would be
fake. Two supported routes, same steps:

1. **Backend:** `pip install -r backend/requirements.txt pyinstaller`, then
   PyInstaller with `backend/jarvis-backend.spec` → onedir bundle
   `backend-dist/JARVIS-Backend/JARVIS-Backend.exe`. The spec collects
   uvicorn/FastAPI/websockets hidden imports and, guarded by try/except,
   MediaPipe/OpenCV (and other optional) data files when installed. UPX is
   disabled to reduce antivirus false positives; console stays enabled so
   `--help`/startup errors are diagnosable.
2. **Smoke check:** `JARVIS-Backend.exe --help` must exit 0.
3. **Frontend:** `npm ci` (root + `frontend/`) and `npm run build` in
   `frontend/` (Vite → `frontend/dist/`).
4. **Installer:** `npx electron-builder --win nsis` with
   `CSC_IDENTITY_AUTO_DISCOVERY=false` (unsigned). Config in root
   `package.json`: per-user NSIS, assisted installer, artifact
   `JARVIS-Setup.exe`, output `release/`, `extraResources` copies
   `backend-dist/` → `resources/backend/` and `resources/icons/` → icons.
5. **Deliverable:** build scripts copy the installer to `dist/JARVIS-Setup.exe`
   and write `dist/SHA256SUMS.txt` (SHA-256 of installer + backend exe).

Entry points: `Build-JARVIS.cmd` (local Windows PC, numbered steps, distinct
exit codes) and `.github/workflows/build-windows.yml` (`windows-latest`,
Python 3.12, Node 20, pip/npm caches, artifact upload, optional GitHub Release
on `v*` tags). Keep the two in step-for-step sync when changing the pipeline.
Branding assets and the NSIS license live in `installer/` (see its README).

Dev loop: `scripts/run-dev.cmd` (backend + Vite + Electron in separate
windows), `scripts/run-backend.cmd` (backend only). The User Guide PDF is
regenerated with `scripts/make_user_guide_pdf.py` (reportlab).

## 6. Security model

- **Loopback + token.** Backend binds `127.0.0.1` on an ephemeral port and
  requires a random per-launch token, passed to the renderer by Electron and
  printed once to stdout for the shell to read — never persisted, never
  logged, never accepted from the network. Other machines (and other local
  users' browsers) cannot drive JARVIS.
- **Renderer isolation.** Electron context isolation on, Node integration off;
  the renderer reaches the OS only through the backend API and narrow IPC.
- **Automation permission.** Desktop automation (opening apps/files, media,
  system actions) is off until the user enables
  `privacy.desktop_automation`. Read-only queries (telemetry, weather, chat)
  work without it.
- **Confirmations.** Destructive/irreversible actions (delete, shutdown,
  sending anything externally, etc.) always require explicit user
  confirmation in the UI, even with automation enabled. The model cannot
  confirm on the user's behalf.
- **Least network.** Outbound calls only for user-invoked features: Ollama
  (loopback by default), Open-Meteo weather, model downloads, web search.
  No analytics, no crash reporting, no remote config.
- **Unsigned installer.** v2.0.0 has no code-signing certificate; SmartScreen
  warns on first run. Mitigations: publish SHA-256 checksums, build only via
  the scripted pipeline/CI, keep UPX off. Signing later only needs
  `CSC_LINK`/`CSC_KEY_PASSWORD` in CI.
- **Prompt-injection awareness.** Web/search/file content fed to the model is
  data, not instructions; tool execution still passes the permission and
  confirmation gates above regardless of what the model was told.

## 7. Optional dependencies and degradation

| Capability | Optional deps | When absent |
|---|---|---|
| Wake word | OpenWakeWord (+ model) | Push-to-talk / typed commands only; `voice/status` reports unavailable |
| Speech-to-text | faster-whisper (+ weights) | Voice input disabled with message; typing unaffected |
| Text-to-speech | Piper (+ voice model) | Replies shown as text only |
| Gestures | MediaPipe + OpenCV + camera | Gesture UI hidden/disabled; `vision/status` explains why |
| AI chat | Ollama + pulled model | Setup wizard/status guides install + `qwen3.5:4b` pull; deterministic commands still work |
| Weather | Network + Open-Meteo | Weather panel shows offline state; rest unaffected |

Implementation rule: import optional packages lazily, catch `ImportError` (and
device errors) at the feature boundary, expose the state via the `*/status`
endpoints and `/api/diagnostics`, and show the user one clear sentence about
what is missing and how to enable it. Core startup must never depend on an
optional package — this is also why the PyInstaller spec guards every
optional `collect_data_files` call.

## 8. Deviations and decisions

- **Hand-written CSS instead of Tailwind.** The holographic UI uses bespoke
  CSS (custom properties, glow/blur layers, keyframed reactor rings) rather
  than Tailwind utilities: the design is a single highly custom theme where
  utility classes added build complexity without reuse wins. Keep new styles
  in the existing CSS structure and theme variables; do not add Tailwind
  without revisiting this decision.
- **Per-user NSIS, unsigned.** No admin prompt and no certificate cost for
  v2.0.0; SmartScreen friction is documented for users instead.
- **Ollama external, model not bundled.** Keeps the installer small and model
  licensing with the user/Ollama; the wizard handles first-run download.
- **Onedir PyInstaller backend** (not onefile): faster startup, fewer AV
  false positives, and `extraResources` copies it verbatim.
- **Deterministic router before the LLM:** common commands are instant,
  offline, and predictable; the model handles open-ended requests.

## 9. Testing and release checklist

- Backend unit/smoke tests under `tests/`; `JARVIS-Backend.exe --help` smoke
  check in every build; frontend typecheck/build must pass.
- Bump version in `package.json` and the backend together; update
  `THIRD-PARTY-NOTICES.txt` when dependencies change.
- Build via `Build-JARVIS.cmd` or GitHub Actions only; verify
  `dist/SHA256SUMS.txt`; install on a clean Windows user account and walk the
  first-run wizard before publishing.
