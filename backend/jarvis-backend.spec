# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller spec for the JARVIS v2.0.0 backend (ClickLytics).

Build (from the project root, inside the build venv):
    python -m PyInstaller --noconfirm --clean ^
        --distpath backend-dist --workpath build/pyinstaller ^
        backend/jarvis-backend.spec

Output (onedir):  backend-dist/JARVIS-Backend/JARVIS-Backend.exe
electron-builder copies that folder into the installed app as
resources/backend/ via `extraResources` (see package.json).

Notes
-----
* Entry point is backend/main.py. Paths below are resolved relative to this
  spec file, so the build works from any working directory / machine.
* Optional heavy dependencies (MediaPipe, OpenCV, faster-whisper, Piper,
  OpenWakeWord, ...) are collected only when installed; the backend is
  designed to degrade gracefully when they are absent, so a missing optional
  package must never fail packaging.
* Console is kept enabled so `--help` / startup errors are visible in logs;
  Electron launches the backend hidden and captures its output.
"""

import os

from PyInstaller.utils.hooks import (
    collect_data_files,
    collect_dynamic_libs,
    collect_submodules,
)

SPEC_DIR = os.path.dirname(os.path.abspath(SPEC))  # noqa: F821 (PyInstaller global)
ENTRY = os.path.join(SPEC_DIR, "main.py")

datas = []
binaries = []
hiddenimports = [
    # Uvicorn picks its loop/protocol implementations dynamically.
    "uvicorn",
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.loops.asyncio",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.protocols.websockets.websockets_impl",
    "uvicorn.protocols.websockets.wsproto_impl",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "uvicorn.lifespan.off",
    # FastAPI / Starlette / pydantic plumbing resolved at runtime.
    "fastapi",
    "starlette",
    "starlette.routing",
    "starlette.websockets",
    "pydantic",
    "pydantic.deprecated",
    "pydantic.deprecated.decorator",
    "websockets",
    "websockets.legacy",
    "websockets.legacy.server",
    "wsproto",
    "h11",
    "httpx",
    "httpcore",
    "anyio",
    "anyio._backends._asyncio",
    "psutil",
    "cryptography",
    "multipart",
    "email_validator",
]

# Whole-package submodule collection for frameworks with dynamic imports,
# plus the backend's own `jarvis` package (backend/jarvis/).
for _pkg in ("uvicorn", "fastapi", "starlette", "jarvis"):
    try:
        hiddenimports += collect_submodules(_pkg)
    except Exception:
        pass  # core import above still applies; build continues

# Speech-to-text is bundled (faster-whisper in requirements.txt): its native
# stack (ctranslate2, onnxruntime, PyAV, tokenizers) ships DLLs/.pyd files
# that PyInstaller's import analysis misses, so collect them explicitly.
for _pkg in ("faster_whisper", "ctranslate2", "onnxruntime", "av", "tokenizers",
             "huggingface_hub", "requests"):
    try:
        binaries += collect_dynamic_libs(_pkg)
    except Exception:
        pass  # guarded: a missing piece degrades STT, never fails packaging
    try:
        datas += collect_data_files(_pkg)
    except Exception:
        pass
    try:
        hiddenimports += collect_submodules(_pkg)
    except Exception:
        pass

# Desktop control + browser agent + screen/OCR stack (requirements.txt):
# pyautogui (mouse/keyboard; pulls pymsgbox/pytweening/pygetwindow/pyrect/
# pyscreeze/pyperclip/mouseinfo), playwright (its driver/ folder ships a
# node.exe + driver JS that import analysis never sees — collect_data_files
# is what bundles it), mss (screenshot DLLs), pytesseract (pure Python; the
# tesseract *binary* is external and OCR degrades to vision without it),
# PIL (imaging DLLs). All guarded: a missing piece degrades that feature
# at runtime, never fails packaging.
for _pkg in ("pyautogui", "pymsgbox", "pytweening", "pygetwindow", "pyrect",
             "pyscreeze", "pyperclip", "mouseinfo",
             "playwright", "mss", "pytesseract", "PIL"):
    try:
        binaries += collect_dynamic_libs(_pkg)
    except Exception:
        pass
    try:
        datas += collect_data_files(_pkg)
    except Exception:
        pass
    try:
        hiddenimports += collect_submodules(_pkg)
    except Exception:
        pass

# Optional packages: bundle their data files (models, .tflite graphs, DLLs)
# only when present. Guarded so packaging succeeds without them.
for _pkg in ("diffusers", "transformers", "accelerate", "safetensors",
             "edge_tts", "torch"):
    try:
        binaries += collect_dynamic_libs(_pkg)
    except Exception:
        pass
    try:
        datas += collect_data_files(_pkg)
    except Exception:
        pass
    try:
        hiddenimports += collect_submodules(_pkg)
    except Exception:
        pass

for _pkg in ("mediapipe", "cv2", "openwakeword", "piper", "numpy"):
    try:
        datas += collect_data_files(_pkg)
    except Exception:
        pass  # optional dependency not installed -> feature degrades at runtime

# Bundle any small static assets shipped beside the backend code, if present.
_tess = os.path.join(SPEC_DIR, "assets", "tesseract")
if os.path.isdir(_tess):
    datas.append((_tess, "tesseract"))
for _name in ("assets", "static", "models"):
    _path = os.path.join(SPEC_DIR, _name)
    if os.path.isdir(_path):
        datas.append((_path, _name))

a = Analysis(
    [ENTRY],
    pathex=[SPEC_DIR],
    binaries=binaries,
    datas=datas,
    hiddenimports=sorted(set(hiddenimports)),
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # GUI / test tooling the backend never uses; keeps the bundle lean.
        "tkinter",
        "matplotlib",
        "pytest",
        "IPython",
        "notebook",
    ],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)  # noqa: F821

exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,  # onedir layout
    name="JARVIS-Backend",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,  # UPX often trips antivirus heuristics; ship unpacked
    console=True,  # --help / startup diagnostics stay visible
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    # icon=os.path.join(SPEC_DIR, "..", "installer", "icon.ico"),  # if added
)

coll = COLLECT(  # noqa: F821
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="JARVIS-Backend",
)
