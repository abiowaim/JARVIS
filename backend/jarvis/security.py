"""Security (v2.1.0): PIN lock + voice authorization, all local.

PIN: PBKDF2-HMAC-SHA256 hashed with per-install salt, rate-limited
attempts, lock screen on start / idle / "lock jarvis". Recovery: delete
the "security" section from config.json in the JARVIS data folder
(documented in Settings) — physical access to the PC is the recovery.

Voice authorization: enrolled speakers (Adnan + his father) record 3
short phrases; a statistical voice profile (log-mel spectral means,
computed locally) is stored ONLY in the data folder — never uploaded.
Honest strength: this is a convenience gate against other people/TV in
the room, not bank-grade biometrics. A heavier speaker-embedding model
can be added later; the profile format is versioned for that.
"""
from __future__ import annotations

import hashlib
import hmac
import io
import json
import math
import os
import time
import wave
from pathlib import Path

ITERATIONS = 200_000
MAX_ATTEMPTS = 5
LOCKOUT_SECONDS = 60


def hash_pin(pin: str, salt: bytes | None = None) -> tuple[str, str]:
    salt = salt or os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", pin.encode(), salt, ITERATIONS)
    return digest.hex(), salt.hex()


def verify_pin(pin: str, digest_hex: str, salt_hex: str) -> bool:
    try:
        expected, _ = hash_pin(pin, bytes.fromhex(salt_hex))
        return hmac.compare_digest(expected, digest_hex)
    except Exception:  # noqa: BLE001
        return False


class SecurityService:
    def __init__(self, config_store, hub, logger):
        self.config_store, self.hub, self.logger = config_store, hub, logger
        cfg = self._cfg()
        # Locked on start when a PIN exists and lock_on_start is on.
        self.locked = bool(cfg.get("pin_hash") and cfg.get("lock_on_start", True))
        self._attempts = 0
        self._lockout_until = 0.0
        self._last_activity = time.time()

    def _cfg(self) -> dict:
        return self.config_store.get().get("security", {}) or {}

    def status(self) -> dict:
        cfg = self._cfg()
        speakers = self._load_speakers()
        return {
            "pin_set": bool(cfg.get("pin_hash")),
            "locked": self.locked,
            "lock_on_start": bool(cfg.get("lock_on_start", True)),
            "idle_lock_minutes": int(cfg.get("idle_lock_minutes") or 0),
            "voice_auth_enabled": bool(cfg.get("voice_auth_enabled")),
            "speaker_threshold": float(cfg.get("speaker_threshold") or 0.72),
            "speakers": [{"name": name, "samples": len(data.get("samples", []))}
                         for name, data in speakers.items()],
            "recovery": "PIN bhool jayein to JARVIS data folder mein "
                        "config.json se 'security' section delete karein.",
        }

    # -- PIN ------------------------------------------------------------------
    def set_pin(self, pin: str) -> dict:
        if not (4 <= len(pin) <= 12) or not pin.isdigit():
            return {"success": False,
                    "reason": "PIN 4-12 digits ka hona chahiye, Sir."}
        digest, salt = hash_pin(pin)
        self.config_store.update({"security": {
            **self._cfg(), "pin_hash": digest, "pin_salt": salt}})
        self.locked = False
        return {"success": True}

    def remove_pin(self, current_pin: str) -> dict:
        cfg = self._cfg()
        if cfg.get("pin_hash") and not verify_pin(
                current_pin, cfg["pin_hash"], cfg.get("pin_salt", "")):
            return {"success": False, "reason": "Current PIN ghalat hai, Sir."}
        new = {**cfg}
        new.pop("pin_hash", None)
        new.pop("pin_salt", None)
        self.config_store.update({"security": new})
        self.locked = False
        return {"success": True}

    def unlock(self, pin: str) -> dict:
        now = time.time()
        if now < self._lockout_until:
            wait = int(self._lockout_until - now)
            return {"success": False,
                    "reason": f"Zyada ghalat koshishein — {wait}s rukain, Sir."}
        cfg = self._cfg()
        if not cfg.get("pin_hash"):
            self.locked = False
            return {"success": True}
        if verify_pin(pin, cfg["pin_hash"], cfg.get("pin_salt", "")):
            self.locked = False
            self._attempts = 0
            self._last_activity = now
            return {"success": True}
        self._attempts += 1
        if self._attempts >= MAX_ATTEMPTS:
            self._lockout_until = now + LOCKOUT_SECONDS
            self._attempts = 0
            self.hub.publish("log", {"level": "warn",
                                     "message": "🔒 PIN lockout (5 ghalat koshishein)"})
        return {"success": False, "reason": "PIN ghalat hai, Sir."}

    def lock(self) -> dict:
        if self._cfg().get("pin_hash"):
            self.locked = True
        return {"success": True, "locked": self.locked}

    def touch(self):
        self._last_activity = time.time()

    def check_idle(self) -> bool:
        minutes = int(self._cfg().get("idle_lock_minutes") or 0)
        if (minutes and self._cfg().get("pin_hash") and not self.locked
                and time.time() - self._last_activity > minutes * 60):
            self.locked = True
            self.hub.publish("log", {"level": "info",
                                     "message": "🔒 Idle lock — JARVIS locked"})
            return True
        return False

    # -- Speaker profiles (local statistical embedding) -----------------------
    def _speakers_path(self) -> Path:
        folder = Path(self.config_store.data_dir) / "security"
        folder.mkdir(parents=True, exist_ok=True)
        return folder / "speakers.json"

    def _load_speakers(self) -> dict:
        try:
            return json.loads(self._speakers_path().read_text())
        except Exception:  # noqa: BLE001
            return {}

    def _save_speakers(self, data: dict):
        self._speakers_path().write_text(json.dumps(data))

    @staticmethod
    def voice_embedding(wav_bytes: bytes) -> list[float] | None:
        """Log-mel spectral profile from 16kHz mono WAV. Pure local math."""
        try:
            with wave.open(io.BytesIO(wav_bytes), "rb") as wav:
                frames = wav.readframes(wav.getnframes())
                rate = wav.getframerate()
                width = wav.getsampwidth()
            if width != 2 or not frames:
                return None
            import struct as _struct
            raw = _struct.unpack(f"<{len(frames) // 2}h", frames)
            if len(raw) < rate // 2:  # <0.5s too short
                return None
            try:
                import numpy as np
            except ImportError:
                return _embedding_pure(raw, rate)
            samples = np.array(raw, dtype=float) / 32768.0
            # Energy-gate frames (noise suppression for profile purity).
            frame_len = int(rate * 0.025)
            hop = int(rate * 0.010)
            mel_filters = _mel_filterbank(rate, n_fft=512, n_mels=24)
            feats = []
            for start in range(0, len(samples) - frame_len, hop):
                frame = samples[start:start + frame_len]
                if float(np.sqrt(np.mean(frame ** 2))) < 0.01:
                    continue  # silence/noise frame
                spectrum = np.abs(np.fft.rfft(frame * np.hanning(frame_len),
                                              n=512)) ** 2
                mel = mel_filters @ spectrum[:257]
                feats.append(np.log(mel + 1e-9))
            if len(feats) < 10:
                return None
            arr = np.array(feats)
            vector = np.concatenate([arr.mean(axis=0), arr.std(axis=0)])
            norm = float(np.linalg.norm(vector))
            return (vector / norm).tolist() if norm else None
        except Exception:  # noqa: BLE001
            return None

    def enroll(self, name: str, wav_bytes: bytes) -> dict:
        embedding = self.voice_embedding(wav_bytes)
        if embedding is None:
            return {"success": False,
                    "reason": "Aawaz clear nahi mili — mic ke qareeb bol kar "
                              "dobara record karein, Sir."}
        speakers = self._load_speakers()
        entry = speakers.setdefault(name.strip(), {"samples": []})
        entry["samples"] = (entry["samples"] + [embedding])[-6:]
        self._save_speakers(speakers)
        return {"success": True, "name": name,
                "samples": len(entry["samples"]),
                "detail": "3 samples best hain (alag alag jumlay)"}

    def verify_voice(self, wav_bytes: bytes) -> dict:
        cfg = self._cfg()
        threshold = float(cfg.get("speaker_threshold") or 0.72)
        embedding = self.voice_embedding(wav_bytes)
        if embedding is None:
            return {"success": False, "matched": False, "score": 0.0,
                    "reason": "aawaz clear nahi"}
        best_name, best_score = None, -1.0
        for name, data in self._load_speakers().items():
            for sample in data.get("samples", []):
                score = _cosine(embedding, sample)
                if score > best_score:
                    best_name, best_score = name, score
        matched = best_score >= threshold
        if not matched:
            self.hub.publish("log", {
                "level": "warn",
                "message": f"🔒 Unknown voice ignored (score "
                           f"{best_score:.2f} < {threshold:.2f})"})
        return {"success": True, "matched": matched, "name": best_name,
                "score": round(float(best_score), 3),
                "threshold": threshold}

    def remove_speaker(self, name: str) -> dict:
        speakers = self._load_speakers()
        speakers.pop(name, None)
        self._save_speakers(speakers)
        return {"success": True}


def _cosine(a: list[float], b: list[float]) -> float:
    if len(a) != len(b):
        return -1.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)


def _mel_filterbank(rate: int, n_fft: int, n_mels: int):
    import numpy as np

    def hz_to_mel(hz):
        return 2595 * np.log10(1 + hz / 700.0)

    def mel_to_hz(mel):
        return 700 * (10 ** (mel / 2595.0) - 1)

    low, high = hz_to_mel(80), hz_to_mel(rate / 2)
    points = mel_to_hz(np.linspace(low, high, n_mels + 2))
    bins = np.floor((n_fft + 1) * points / rate).astype(int)
    filters = np.zeros((n_mels, n_fft // 2 + 1))
    for m in range(1, n_mels + 1):
        left, center, right = bins[m - 1], bins[m], bins[m + 1]
        for k in range(left, center):
            if center > left:
                filters[m - 1, k] = (k - left) / (center - left)
        for k in range(center, right):
            if right > center:
                filters[m - 1, k] = (right - k) / (right - center)
    return filters


def _embedding_pure(raw, rate: int) -> list[float] | None:
    """Numpy-free fallback: log band-energy profile (24 mel-ish bands)."""
    import cmath
    samples = [x / 32768.0 for x in raw]
    frame_len = int(rate * 0.025)
    hop = int(rate * 0.010)
    bands = [80 * (1.25 ** i) for i in range(24)]  # 80Hz..~6kHz
    feats = []
    for start in range(0, len(samples) - frame_len, hop):
        frame = samples[start:start + frame_len]
        rms = math.sqrt(sum(x * x for x in frame) / len(frame))
        if rms < 0.01:
            continue
        row = []
        for freq in bands:
            total = 0j
            step = -2j * math.pi * freq / rate
            for i, x in enumerate(frame):
                total += x * cmath.exp(step * i)
            row.append(math.log(abs(total) ** 2 + 1e-9))
        feats.append(row)
    if len(feats) < 10:
        return None
    means, stds = [], []
    for col in zip(*feats):
        mean = sum(col) / len(col)
        means.append(mean)
        stds.append(math.sqrt(sum((v - mean) ** 2 for v in col) / len(col)))
    vector = means + stds
    norm = math.sqrt(sum(v * v for v in vector)) or 1.0
    return [v / norm for v in vector]
