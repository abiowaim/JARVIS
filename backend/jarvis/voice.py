"""Voice: lazy optional faster-whisper STT, Piper TTS, openWakeWord."""
from __future__ import annotations

import importlib.util
import io
import threading
from pathlib import Path


def _has(module: str) -> bool:
    return importlib.util.find_spec(module) is not None


def voice_status(config: dict | None = None) -> dict:
    stt = _has("faster_whisper")
    tts = _has("piper")
    wake = _has("openwakeword")
    audio = _has("sounddevice")
    return {
        "stt": {"available": stt, "engine": "faster-whisper",
                "detail": "ready" if stt else "Install faster-whisper (requirements-optional.txt)."},
        "tts": {"available": tts, "engine": "piper",
                "detail": "ready" if tts else "Install piper-tts (requirements-optional.txt)."},
        "wake_word": {"available": wake, "engine": "openwakeword",
                      "word": (config or {}).get("voice", {}).get("wake_word", "Jarvis"),
                      "detail": "ready" if wake else "Install openwakeword (requirements-optional.txt)."},
        "audio_io": {"available": audio, "engine": "sounddevice"},
        "available": bool(stt or tts),
    }


class VoiceService:
    def __init__(self, config_store, logger):
        self.config_store = config_store
        self.logger = logger
        self._stt_model = None
        self._stt_lock = threading.Lock()
        self._wake_model = None

    def status(self) -> dict:
        return voice_status(self.config_store.get())

    def transcribe(self, wav_bytes: bytes) -> dict:
        if not _has("faster_whisper"):
            return {"success": False, "reason": "Speech-to-text unavailable: faster-whisper is not installed."}
        if not wav_bytes:
            return {"success": False, "reason": "Empty audio upload."}
        try:
            from faster_whisper import WhisperModel  # type: ignore

            cfg = self.config_store.get().get("voice", {})
            with self._stt_lock:
                if self._stt_model is None:
                    self._stt_model = WhisperModel(cfg.get("stt_model", "base"), device="cpu", compute_type="int8")
                segments, info = self._stt_model.transcribe(io.BytesIO(wav_bytes), language=cfg.get("language") or None)
                text = "".join(seg.text for seg in segments).strip()
            return {"success": True, "text": text, "language": getattr(info, "language", None)}
        except Exception as exc:  # noqa: BLE001
            self.logger.exception("transcription failed")
            return {"success": False, "reason": f"Transcription failed: {exc}"}

    def speak(self, text: str) -> tuple[bytes | None, dict]:
        """Return (wav_bytes, status). wav_bytes is None when TTS unavailable."""
        if not _has("piper"):
            return None, {"success": False, "reason": "Text-to-speech unavailable: piper-tts is not installed."}
        cfg = self.config_store.get().get("voice", {})
        model_path = cfg.get("tts_model_path") or ""
        if not model_path or not Path(model_path).exists():
            return None, {"success": False,
                          "reason": "Piper voice model not configured. Set voice.tts_model_path to a downloaded .onnx voice."}
        try:
            import wave

            from piper.voice import PiperVoice  # type: ignore

            voice = PiperVoice.load(model_path)
            buf = io.BytesIO()
            with wave.open(buf, "wb") as wav_file:
                voice.synthesize_wav(text, wav_file)
            return buf.getvalue(), {"success": True, "engine": "piper"}
        except Exception as exc:  # noqa: BLE001
            self.logger.exception("TTS failed")
            return None, {"success": False, "reason": f"TTS failed: {exc}"}

    def wake_word_detect(self, pcm16) -> dict:
        """Run one openWakeWord prediction over int16 PCM samples (numpy array)."""
        if not _has("openwakeword"):
            return {"success": False, "reason": "Wake word unavailable: openwakeword is not installed."}
        try:
            from openwakeword.model import Model  # type: ignore

            if self._wake_model is None:
                self._wake_model = Model()
            scores = self._wake_model.predict(pcm16)
            best = max(scores.items(), key=lambda kv: kv[1]) if scores else (None, 0.0)
            return {"success": True, "detected": bool(best[1] >= 0.5), "model": best[0], "score": float(best[1])}
        except Exception as exc:  # noqa: BLE001
            return {"success": False, "reason": f"Wake word detection failed: {exc}"}
