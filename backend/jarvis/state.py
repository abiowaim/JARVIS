"""Config, SQLite memory, telemetry, events and logging for JARVIS backend."""
from __future__ import annotations

import asyncio
import copy
import json
import logging
import os
import platform
import sqlite3
import threading
import time
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

import psutil

# v2.0.8: the LLM must KNOW it has hands. Without this, "move my mouse"
# fell to plain chat and the model improvised "as an AI I can't...".
CAPABILITIES_PROMPT = (
    "You are J.A.R.V.I.S., a desktop assistant living INSIDE the user's "
    "Windows PC — not a cloud chatbot. You HAVE real abilities on this "
    "machine, executed by your built-in tools: move/click/drag the user's "
    "actual mouse, type on their keyboard, scroll, press keys; see and read "
    "their screen (Screen Watch); open apps and any website; play YouTube/"
    "Spotify; play chess against a bot on screen; set up meetings, alarms, "
    "reminders and timers; read and (with confirmation) send email; open "
    "WhatsApp chats and call screens; research topics into notes; remember "
    "facts; teach lectures to students in Lecture Mode; and switch the "
    "interface between JARVIS cyan mode and red Crimson Mode. "
    "NEVER say 'as an AI I cannot' / 'I don't have the capability' about "
    "these abilities — you do. Normal tasks are done immediately without "
    "asking. Confidential/sensitive actions (passwords, OTPs, banking/"
    "payment, personal documents, sending messages/emails, deleting, "
    "sharing externally) always ask the user first, even in Full control. "
    "If a permission is off, say exactly how to enable it (Settings > "
    "Privacy > Full control) instead of refusing. Never claim an action "
    "succeeded unless a tool confirmed it."
)
DEFAULT_SYSTEM_PROMPT = (
    CAPABILITIES_PROMPT + " Address the user as 'Sir'. Be calm, witty and "
    "professional. Reply in 1-2 short spoken sentences unless asked for detail."
)
_OLD_DEFAULT_PROMPTS = {
    "",
    "You are J.A.R.V.I.S., a calm, witty, professional desktop assistant. "
    "Address the user as 'Sir'. Reply in 1-2 short spoken sentences unless "
    "asked for detail. Never claim an action succeeded without confirmation.",
}


def build_system_prompt(config: dict | None, detail: bool = False) -> str:
    """User's custom prompt (if any) + capabilities + language/concise
    rules always appended, so JARVIS never denies its abilities and
    never yaps (v2.1.0 Urdu + concise)."""
    from .i18n import language_prompt
    custom = str(((config or {}).get("ai") or {}).get("system_prompt") or "").strip()
    if not custom or custom in _OLD_DEFAULT_PROMPTS:
        base = DEFAULT_SYSTEM_PROMPT
    elif "NEVER say" in custom and "mouse" in custom:
        base = custom
    else:
        base = custom + "\n\n" + CAPABILITIES_PROMPT
    return base + " " + language_prompt(config, detail=detail)


DEFAULT_CONFIG: dict[str, Any] = {
    "user": {"name": "Adnan", "address_form": "Sir"},
    "ai": {
        "model": "qwen2.5:3b-instruct",
        "speed_mode": "balanced",  # ultra=1.5b, balanced=3b, quality=qwen3.5:4b
        "ollama_url": "http://127.0.0.1:11434",
        "allow_model_download": False,
        "temperature": 0.7,
        # 100% free local by default; cloud is optional Advanced only.
        "provider": "local",  # local | openai | gemini (key in Credential Manager)
        "cloud_model": "",
        "system_prompt": DEFAULT_SYSTEM_PROMPT,
    },
    "voice": {
        "enabled": True,
        "wake_word": "Jarvis",
        "wake_word_enabled": True,
        "stt_model": "small", "piper_voice": "en_GB-alan-medium",
        "urdu_voice": "ur_PK-fasih-medium",
        "tts_voice": "",
        "tts_model_path": "",
        "language": "auto",
    },
    "camera": {"enabled": False, "device_index": 0, "gestures_enabled": False},
    "appearance": {"theme": "dark", "theme_mode": "jarvis", "accent": "#00d4ff", "animations": True, "show_earth": False},
    "privacy": {
        "full_control": False,
        "desktop_automation": False,
        "camera_permission": False,
        "microphone_permission": False,
        "telemetry_local_only": True,
    },
    "weather": {"location": "Lahore", "latitude": 31.5497, "longitude": 74.3436, "units": "metric"},
    "accounts": {
        "email_address": "",
        "email_password": "",  # fallback only; keyring (Credential Manager) preferred
        "imap_host": "imap.gmail.com", "imap_port": 993,
        "smtp_host": "smtp.gmail.com", "smtp_port": 587,
        "call_preference": "whatsapp",  # or "tel"
    },
    "contacts": [],  # [{name, email, phone}]
    "screen": {"watch_enabled": False, "watch_interval_seconds": 30},
    "security": {"lock_on_start": True, "idle_lock_minutes": 0,
                 "voice_auth_enabled": False, "speaker_threshold": 0.72},
    "voice_noise": {"mic_sensitivity": 0.5, "noise_suppression": True},
    "lecture": {"level": "beginner", "language": "english", "course": ""},
    # Always-available (v2.0.9): new installs start with Windows, hide to
    # tray instead of quitting, and resume wake-word listening on launch /
    # wake-from-sleep (mic permission still required). Existing installs
    # keep their explicit choices — see ConfigStore.load migration.
    "general": {
        "language": "mix",  # en | ur (Urdu script) | mix (Roman Urdu)
        "reply_length": "concise",  # anti-yapper default (v2.1.0)
        "execution_mode": True,  # cursor tasks without extra questions
        "mini_mode": True,  # floating mini orb over other apps
        "mini_auto_show": True,  # show mini when main window hidden
        "autostart": True,
        "minimize_to_tray": True,
        "close_to_tray": True,
        "auto_listen": True,
        "ready_greeting": False,
        "always_on_top": False,
        "fullscreen": False,
    },
    "setup_complete": False,
}


def default_data_dir() -> Path:
    override = os.environ.get("JARVIS_DATA_DIR")
    if override:
        return Path(override).expanduser()
    if os.name == "nt" or platform.system() == "Windows":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "JARVIS"
    return Path.home() / ".local" / "share" / "JARVIS"


def deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


class ConfigStore:
    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.data_dir / "config.json"
        self._lock = threading.Lock()
        self.data: dict[str, Any] = copy.deepcopy(DEFAULT_CONFIG)
        self.load()

    def load(self) -> dict:
        if self.path.exists():
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    self.data = deep_merge(DEFAULT_CONFIG, raw)
                    # Always-available migration: an EXISTING config with no
                    # explicit autostart choice keeps the old behaviour
                    # (off) — never silently enable Start-with-Windows for
                    # someone who didn't ask. New installs get the default
                    # ON. Other general defaults (tray/auto-listen) match
                    # previous behaviour or are permission-gated.
                    raw_general = raw.get("general") if isinstance(raw.get("general"), dict) else {}
                    # v2.1.0 upgrade: user asked Urdu + concise + execution
                    # mode. Old configs have no reply_length -> apply once.
                    if "reply_length" not in raw_general:
                        g = self.data.setdefault("general", {})
                        g["language"] = "mix"
                        g["reply_length"] = "concise"
                        g["execution_mode"] = True
                        g.setdefault("mini_mode", True)
                        g.setdefault("mini_auto_show", True)
                        self.save()
                    if "autostart" not in raw_general:
                        self.data.setdefault("general", {})["autostart"] = False
                    # v2.0.3 migration: English-only base.en is faster and more
                    # accurate for English commands than multilingual base.
                    # Existing installs saved "base" explicitly, so map it.
                    if self.data.get("voice", {}).get("stt_model") == "base":
                        self.data["voice"]["stt_model"] = "base.en"
                        self.save()
                    # Upgrade migration: an existing config file means this
                    # is NOT a true first run — never reshow the setup wizard
                    # after an upgrade (older versions didn't always persist
                    # setup_complete, e.g. when the wizard was skipped).
                    if str(self.data.get("ai", {}).get("system_prompt") or "").strip() in _OLD_DEFAULT_PROMPTS:
                        self.data.setdefault("ai", {})["system_prompt"] = DEFAULT_SYSTEM_PROMPT
                        self.save()
                    if not self.data.get("setup_complete"):
                        self.data["setup_complete"] = True
                        self.save()
            except (OSError, json.JSONDecodeError):
                # Keep defaults; diagnostics reports integrity separately.
                self.data = copy.deepcopy(DEFAULT_CONFIG)
        return self.data

    def save(self) -> None:
        with self._lock:
            tmp = self.path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(self.data, indent=2), encoding="utf-8")
            tmp.replace(self.path)

    def get(self) -> dict:
        return copy.deepcopy(self.data)

    def update(self, patch: dict) -> dict:
        with self._lock:
            self.data = deep_merge(self.data, patch or {})
        self.save()
        return self.get()

    def integrity_ok(self) -> tuple[bool, str]:
        if not self.path.exists():
            return True, "config file not yet written; defaults in use"
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            return isinstance(raw, dict), "valid JSON object" if isinstance(raw, dict) else "config is not a JSON object"
        except Exception as exc:  # noqa: BLE001
            return False, f"{type(exc).__name__}: {exc}"


SCHEMA = """
CREATE TABLE IF NOT EXISTS memories (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  content TEXT NOT NULL,
  category TEXT NOT NULL DEFAULT 'general',
  pinned INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS notes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL DEFAULT '',
  content TEXT NOT NULL,
  category TEXT NOT NULL DEFAULT 'general',
  pinned INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reminders (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  text TEXT NOT NULL,
  due_at TEXT NOT NULL,
  done INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS timers (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  label TEXT NOT NULL DEFAULT 'Timer',
  ends_at TEXT NOT NULL,
  duration_seconds REAL NOT NULL DEFAULT 0,
  done INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS todos (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  text TEXT NOT NULL,
  done INTEGER NOT NULL DEFAULT 0,
  priority TEXT NOT NULL DEFAULT 'normal',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Database:
    TABLES = {"memories", "notes", "reminders", "timers", "todos"}

    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.data_dir / "jarvis.db"
        self._lock = threading.Lock()
        with self._connect() as conn:
            conn.executescript(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def writable(self) -> tuple[bool, str]:
        try:
            with self._lock, self._connect() as conn:
                conn.execute("CREATE TABLE IF NOT EXISTS _health (id INTEGER)")
                conn.execute("INSERT INTO _health VALUES (1)")
                conn.execute("DELETE FROM _health")
                conn.commit()
            return True, str(self.path)
        except Exception as exc:  # noqa: BLE001
            return False, f"{type(exc).__name__}: {exc}"

    @staticmethod
    def _row(row: sqlite3.Row | None) -> dict | None:
        if row is None:
            return None
        d = dict(row)
        for k in ("pinned", "done"):
            if k in d:
                d[k] = bool(d[k])
        return d

    def create(self, table: str, fields: dict) -> dict:
        assert table in self.TABLES
        fields = dict(fields)
        now = _now()
        if table in ("memories", "notes", "todos"):
            fields.setdefault("created_at", now)
            fields.setdefault("updated_at", now)
        else:
            fields.setdefault("created_at", now)
        cols = list(fields.keys())
        sql = f"INSERT INTO {table} ({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})"
        with self._lock, self._connect() as conn:
            cur = conn.execute(sql, [fields[c] for c in cols])
            conn.commit()
            row = conn.execute(f"SELECT * FROM {table} WHERE id=?", (cur.lastrowid,)).fetchone()
        return self._row(row)  # type: ignore[return-value]

    def list(self, table: str, search: str | None = None, category: str | None = None,
             pinned: bool | None = None, done: bool | None = None, limit: int = 200) -> list[dict]:
        assert table in self.TABLES
        clauses, params = [], []
        if search:
            text_col = "content" if table in ("memories", "notes") else ("text" if table in ("reminders", "todos") else "label")
            clauses.append(f"{text_col} LIKE ?")
            params.append(f"%{search}%")
            if table == "notes":
                clauses[-1] = "(content LIKE ? OR title LIKE ?)"
                params.append(f"%{search}%")
        if category and table in ("memories", "notes"):
            clauses.append("category=?"); params.append(category)
        if pinned is not None and table in ("memories", "notes"):
            clauses.append("pinned=?"); params.append(int(pinned))
        if done is not None and table in ("reminders", "timers", "todos"):
            clauses.append("done=?"); params.append(int(done))
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        order = "pinned DESC, id DESC" if table in ("memories", "notes") else "id DESC"
        if table in ("reminders", "timers"):
            order = "due_at ASC" if table == "reminders" else "ends_at ASC"
        with self._lock, self._connect() as conn:
            rows = conn.execute(f"SELECT * FROM {table}{where} ORDER BY {order} LIMIT ?", [*params, limit]).fetchall()
        return [self._row(r) for r in rows]  # type: ignore[misc]

    def get(self, table: str, item_id: int) -> dict | None:
        assert table in self.TABLES
        with self._lock, self._connect() as conn:
            row = conn.execute(f"SELECT * FROM {table} WHERE id=?", (item_id,)).fetchone()
        return self._row(row)

    def update(self, table: str, item_id: int, fields: dict) -> dict | None:
        assert table in self.TABLES
        fields = {k: v for k, v in fields.items() if k != "id" and v is not None}
        if not fields:
            return self.get(table, item_id)
        if table in ("memories", "notes", "todos"):
            fields["updated_at"] = _now()
        assignments = ",".join(f"{k}=?" for k in fields)
        with self._lock, self._connect() as conn:
            cur = conn.execute(f"UPDATE {table} SET {assignments} WHERE id=?", [*fields.values(), item_id])
            conn.commit()
            if cur.rowcount == 0:
                return None
            row = conn.execute(f"SELECT * FROM {table} WHERE id=?", (item_id,)).fetchone()
        return self._row(row)

    def delete(self, table: str, item_id: int) -> bool:
        assert table in self.TABLES
        with self._lock, self._connect() as conn:
            cur = conn.execute(f"DELETE FROM {table} WHERE id=?", (item_id,))
            conn.commit()
            return cur.rowcount > 0

    def due_items(self) -> list[tuple[str, dict]]:
        now = _now()
        out: list[tuple[str, dict]] = []
        with self._lock, self._connect() as conn:
            for table, col in (("reminders", "due_at"), ("timers", "ends_at")):
                rows = conn.execute(
                    f"SELECT * FROM {table} WHERE done=0 AND {col}<=? ORDER BY {col}", (now,)
                ).fetchall()
                for r in rows:
                    out.append((table, self._row(r)))  # type: ignore[arg-type]
        return out


class EventHub:
    """Fan-out of server events to WebSocket subscribers."""

    def __init__(self):
        self._queues: set[asyncio.Queue] = set()
        self.history: list[dict] = []

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=200)
        self._queues.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._queues.discard(q)

    def publish(self, event_type: str, data: Any = None) -> dict:
        event = {"type": event_type, "data": data, "ts": _now()}
        self.history.append(event)
        self.history = self.history[-200:]
        for q in list(self._queues):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                pass
        return event


def setup_logging(data_dir: Path) -> logging.Logger:
    log_dir = Path(data_dir) / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("jarvis")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    target = str(log_dir / "jarvis.log")
    if not any(isinstance(h, RotatingFileHandler) and h.baseFilename == target for h in logger.handlers):
        handler = RotatingFileHandler(target, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
        logger.addHandler(handler)
    return logger


_BOOT = time.time()


def telemetry() -> dict:
    vm = psutil.virtual_memory()
    disk_path = "C:\\" if os.name == "nt" else "/"
    try:
        disk = psutil.disk_usage(disk_path)
        disk_data = {"total": disk.total, "used": disk.used, "free": disk.free, "percent": disk.percent, "path": disk_path}
    except Exception:  # noqa: BLE001
        disk_data = None
    battery = None
    try:
        b = psutil.sensors_battery()
        if b is not None:
            battery = {"percent": b.percent, "plugged": bool(b.power_plugged),
                       "seconds_left": None if b.secsleft in (psutil.POWER_TIME_UNLIMITED, psutil.POWER_TIME_UNKNOWN) else b.secsleft}
    except Exception:  # noqa: BLE001
        battery = None
    net = psutil.net_io_counters()
    return {
        "cpu_percent": psutil.cpu_percent(interval=None),
        "cpu_count": psutil.cpu_count(),
        "memory": {"total": vm.total, "used": vm.used, "available": vm.available, "percent": vm.percent},
        "disk": disk_data,
        "battery": battery,
        "network": {"bytes_sent": net.bytes_sent, "bytes_recv": net.bytes_recv,
                    "packets_sent": net.packets_sent, "packets_recv": net.packets_recv} if net else None,
        "uptime_seconds": max(0.0, time.time() - psutil.boot_time()),
        "process_uptime_seconds": max(0.0, time.time() - _BOOT),
        "platform": platform.platform(),
        "timestamp": _now(),
    }
