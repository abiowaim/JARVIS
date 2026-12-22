# JARVIS Installer — Packaging Notes

JARVIS v2.0.0 (publisher: **ClickLytics**) ships as a single Windows installer,
**`JARVIS-Setup.exe`**, produced by [electron-builder](https://www.electron.build/)
with the NSIS target. This folder holds the installer-facing assets and notes;
the electron-builder configuration itself lives in the root `package.json`
(`build` key) and is owned by the Electron app code.

## What the installer does

| Item | Value |
|---|---|
| Installer file | `dist/JARVIS-Setup.exe` |
| Install mode | Per-user (no administrator rights required) |
| Install location | `%LOCALAPPDATA%\Programs\JARVIS` |
| User data | `%LOCALAPPDATA%\JARVIS` (config, memory, logs, downloaded models) |
| Bundled backend | PyInstaller onedir build copied via electron-builder `extraResources` (`backend-dist/` → `resources\backend\`, so the exe is `resources\backend\JARVIS-Backend\JARVIS-Backend.exe`) |
| Shortcuts | Desktop + Start Menu ("JARVIS") |
| Uninstaller | Standard Windows uninstaller; removes the program folder, keeps user data unless the user deletes `%LOCALAPPDATA%\JARVIS` manually |
| Code signing | **Unsigned** in v2.0.0 (see SmartScreen note below) |
| License page | `installer/license.txt` |

Expected electron-builder settings (in root `package.json`, for reference —
not duplicated here so there is a single source of truth):

- `appId`: e.g. `com.clicklytics.jarvis`
- `productName`: `JARVIS`
- `win.target`: `nsis`, `nsis.oneClick`: `false` (assisted installer so the
  license page is shown), `nsis.perMachine`: `false`
- `nsis.artifactName`: `JARVIS-Setup.${ext}`
- `nsis.license`: `installer/license.txt`
- `extraResources`: `backend-dist` → `backend` (plus `resources/icons` → `icons`)
- `directories.output`: `release` (build scripts copy the installer to `dist/`)

## Building the installer

The installer can only be built on Windows (or a Windows CI runner) — NSIS and
the PyInstaller backend are Windows-native. Two supported routes:

1. **Local Windows PC:** install Python 3.12 + Node.js 20, then double-click
   `Build-JARVIS.cmd` in the project root. Output: `dist\JARVIS-Setup.exe`
   plus `dist\SHA256SUMS.txt`.
2. **GitHub Actions:** push the repo to GitHub, open **Actions → Build Windows
   Installer → Run workflow**, then download the `JARVIS-Setup` artifact.
   Pushing a `v*` tag also attaches the installer to a GitHub Release.

There is intentionally **no** pre-built `JARVIS-Setup.exe` in this repository,
and none can be produced on Linux/macOS without Wine — any such file would be
fake. Always build it with one of the two routes above and verify the SHA-256
in `dist/SHA256SUMS.txt` before distributing.

## Unsigned executable & Windows SmartScreen

v2.0.0 is not code-signed (signing certificates cost money and require identity
verification). Consequences users will see:

- On first download/run, SmartScreen shows **"Windows protected your PC"**.
  The user must click **More info → Run anyway** to install. This is expected
  for unsigned indie software and is explained in the User Guide.
- Some antivirus tools may scan the PyInstaller backend on first launch, making
  the first start slower. UPX compression is deliberately disabled in
  `backend/jarvis-backend.spec` to reduce false positives.
- If ClickLytics later buys a code-signing certificate, set `CSC_LINK` /
  `CSC_KEY_PASSWORD` (or an EV cert) in CI and remove
  `CSC_IDENTITY_AUTO_DISCOVERY=false`; no other packaging change is needed.

## Branding assets

Place/replace these files and reference them from the `build` config in
`package.json`. electron-builder generates the required sizes from a single
large source where possible.

| Asset | Location (suggested) | Spec |
|---|---|---|
| App icon (Windows) | `installer/icon.ico` | Multi-size ICO, at least 256×256 (16/24/32/48/64/128/256) |
| App icon source | `installer/icon.png` | 1024×1024 PNG, transparent background, arc-reactor motif |
| NSIS sidebar | `installer/installerSidebar.bmp` | 164×314 BMP (welcome/finish pages) |
| NSIS header | `installer/installerHeader.bmp` | 150×57 BMP (inner pages) |
| License | `installer/license.txt` | Plain text, shown by NSIS (already provided) |

Design direction: dark navy/black background, cyan holographic arc-reactor
ring, clean geometric sans-serif wordmark "J.A.R.V.I.S." — matching the app's
holographic UI. Keep the icon legible at 16×16 (bold ring, no fine text).
Only use artwork ClickLytics owns or has licensed; third-party component
licenses are listed in `../THIRD-PARTY-NOTICES.txt`.

## Release checklist

1. Bump `version` in `package.json` (and backend version string) together.
2. Build via `Build-JARVIS.cmd` or GitHub Actions; never hand-assemble `dist/`.
3. Verify `dist/SHA256SUMS.txt` matches the uploaded `JARVIS-Setup.exe`.
4. Install on a clean Windows user account; confirm first-run wizard, backend
   health, and uninstall all work.
5. Publish the checksum alongside the download so users can verify integrity.
