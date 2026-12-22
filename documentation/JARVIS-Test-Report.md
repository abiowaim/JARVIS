# J.A.R.V.I.S. v2.0.0 — Test Report

Date: 2026-12-23. Environment: Linux VM (Python 3.12.3, Node v24.22.1, npm 10.9.4, ~7.8 GB RAM).
No Windows, no Wine/NSIS, no camera/microphone hardware, no local Ollama in this environment.
Every PASS below was actually executed here; anything requiring Windows or hardware is marked NOT TESTED.

## Backend unit tests — PASS (27/27)

`python -m pytest tests -q` → **27 passed, 0 failed** (1 unrelated Starlette deprecation warning).
Coverage: deterministic command router (time/date/battery/status/greeting/help/calculator incl.
injection rejection/unit conversion/power confirmation gate), memory/notes/reminders/todos CRUD +
search + pin, config persistence, telemetry shape, gesture classifier on synthetic 21-landmark sets
(open palm, pinch, fist, thumbs up/down, victory, point) + swipe + two-hand zoom, auth rejection
(REST + WebSocket), weather parsing with mocked httpx transport + offline cache fallback, Ollama
offline status/chat/pull-consent handling, diagnostics/setup endpoints, WebSocket telemetry.
Re-run by the coordinator after integration fix (memory `?q=` alias): still 27 passed.

## Backend smoke test — PASS (8/8)

`python scripts/smoke_test.py` starts the real server as a subprocess with a token:
`/health`, `/api/telemetry`, auth 401 without token, WebSocket connect + telemetry event,
command "what time is it" → spoken-style reply, memory save + recall via command,
`/api/diagnostics` (17 real checks). All 8 PASS, exit code 0.

## Live integration probe — PASS

Coordinator probe against a running backend: `/health` 200, `/api/config` 200,
`/api/ai/status` graceful offline (`available:false`, default model `qwen3.5:4b`),
memory POST 201, battery command honest "No battery detected" on this VM,
calculator "15 * 4 + 2" → 62, shutdown command correctly returns `needs_confirmation:true`
without executing, setup/voice/vision status endpoints return clear unavailable reasons
(optional deps not installed). One bug found and fixed: frontend memory search used `?q=`
while backend expected `?search=` — backend now accepts both.

## Frontend build — PASS

`cd frontend && npm install && npm run build` (tsc --noEmit + Vite): zero TypeScript errors.
Bundle: main JS 216.9 kB (gzip 66.5 kB), Three.js Earth chunk 481.6 kB (gzip 122.9 kB,
lazy-loaded), CSS 50.6 kB (gzip 19.8 kB), total dist ≈1.8 MB incl. locally bundled fonts
(no Google CDN). Vite `base: './'` verified for Electron `file://` loading.
Every `/api/...` path referenced by the frontend exists in the backend route table (checked by grep).
Root `npm install` (electron 33.4.11, electron-builder 25.1.8) OK; `node --check` passes on
`electron/main.js` and `electron/preload.js`. Icons generated and verified: icon.png 512×512,
icon.ico multi-size 16–256.

## Packaging config — PASS (static) / NOT TESTED (Windows execution)

- `.github/workflows/build-windows.yml` parses as valid YAML (12 steps, windows-latest).
- `backend/jarvis-backend.spec` compiles (`py_compile`); onedir, name `JARVIS-Backend`,
  guarded optional-dep data collection.
- `Build-JARVIS.cmd` written with step error codes and CRLF endings; not executed (no Windows).
- `npx electron-builder --win nsis` attempted on Linux: it packed `win-unpacked/` but failed at
  the Windows signing/packaging step (no Wine). **No JARVIS-Setup.exe was produced here, and none
  is claimed.** The partial output was deleted.

## NOT TESTED (with reasons)

| Area | Status | Reason |
|---|---|---|
| JARVIS-Setup.exe install on clean Windows 10/11 | NOT TESTED | No Windows in this environment; build via GitHub Actions or Build-JARVIS.cmd |
| PyInstaller backend exe (DLLs, cryptography `_rust` import) | NOT TESTED | PyInstaller cannot cross-compile Windows binaries from Linux; diagnostics endpoint checks Fernet import at runtime on the target |
| Windows app launch / media keys / volume / lock / power | NOT TESTED | win32-only code paths; structured-failure paths tested on Linux |
| Ollama inference with qwen3.5:4b (streaming, tool calls) | NOT TESTED | No Ollama/model in this VM; offline handling tested |
| Wake word, faster-whisper STT, Piper TTS (real audio) | NOT TESTED | Optional deps not installed (RAM/timebox), no mic/speaker; status/unavailable paths tested |
| Camera hand tracking with real webcam | NOT TESTED | No camera; gesture classifier unit-tested on synthetic landmarks |
| Electron GUI, tray, global shortcut, autostart | NOT TESTED | Headless Linux VM; code + syntax verified only |
| Live Open-Meteo weather fetch | NOT TESTED | Mocked transport + offline fallback tested instead |
| Upgrade/uninstall/rollback, spaces/Unicode paths | NOT TESTED | Requires Windows installer run |
| Visual QA at 1366×768–2560×1440, display scaling | NOT TESTED | No display; responsive CSS written but unverified visually |

## Known limitations

- Earth landmass is a coarse point-cloud approximation, not geo-accurate coastlines.
- Speech transcription in Electron depends on the backend voice service (Web Speech API is
  generally absent in Electron); UI states this honestly.
- Absolute volume-set on Windows is approximate (2%-step key presses).
- Installer is unsigned: Windows SmartScreen will warn until a code-signing certificate is used
  (documented in the user guide).
