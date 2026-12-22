"""Real diagnostics checks."""
from __future__ import annotations

import importlib
import platform
import shutil
import sys
from pathlib import Path

IMPORT_CHECKS = [
    ("fastapi", "fastapi"), ("uvicorn", "uvicorn"), ("psutil", "psutil"), ("httpx", "httpx"),
    ("cryptography", "cryptography"), ("cv2 (opencv)", "cv2"), ("mediapipe", "mediapipe"),
    ("faster_whisper", "faster_whisper"), ("piper", "piper"), ("openwakeword", "openwakeword"),
]


def _check(name: str, ok: bool, detail: str) -> dict:
    return {"name": name, "ok": bool(ok), "detail": detail}


async def run_diagnostics(db, config_store, ollama, data_dir: Path) -> dict:
    checks: list[dict] = []
    checks.append(_check("python", sys.version_info >= (3, 10), platform.python_version()))
    for label, module in IMPORT_CHECKS:
        try:
            mod = importlib.import_module(module)
            version = getattr(mod, "__version__", "installed")
            checks.append(_check(f"import:{label}", True, str(version)))
        except Exception as exc:  # noqa: BLE001
            optional = module in ("cv2", "mediapipe", "faster_whisper", "piper", "openwakeword")
            checks.append(_check(f"import:{label}", False,
                                 f"{'optional, not installed' if optional else 'missing'} ({type(exc).__name__})"))
    try:
        from cryptography.fernet import Fernet

        key = Fernet.generate_key()
        token = Fernet(key).encrypt(b"jarvis")
        ok = Fernet(key).decrypt(token) == b"jarvis"
        checks.append(_check("cryptography:fernet", ok, "Fernet encrypt/decrypt round-trip"))
    except Exception as exc:  # noqa: BLE001
        checks.append(_check("cryptography:fernet", False, f"{type(exc).__name__}: {exc}"))
    ok, detail = db.writable()
    checks.append(_check("database_writable", ok, detail))
    ok, detail = config_store.integrity_ok()
    checks.append(_check("config_integrity", ok, detail))
    try:
        usage = shutil.disk_usage(data_dir)
        checks.append(_check("disk_space", usage.free > 100 * 1024 * 1024,
                             f"{usage.free / 1e9:.1f} GB free of {usage.total / 1e9:.1f} GB"))
    except Exception as exc:  # noqa: BLE001
        checks.append(_check("disk_space", False, str(exc)))
    status = await ollama.status()
    checks.append(_check("ollama_reachable", status["available"],
                         status.get("detail", status["url"]) if not status["available"] else status["url"]))
    checks.append(_check("model_present", status["model_present"],
                         f"{status['default_model']} {'present' if status['model_present'] else 'not downloaded'}"))
    core_ok = all(c["ok"] for c in checks if not c["name"].startswith("import:")
                  or c["name"] in ("import:fastapi", "import:uvicorn", "import:psutil",
                                    "import:httpx", "import:cryptography"))
    return {"ok": core_ok, "checks": checks, "platform": platform.platform()}
