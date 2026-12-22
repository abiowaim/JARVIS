"""Voice: bundled faster-whisper STT (model downloads on first use),
optional Piper TTS / openWakeWord. Wake-word matching happens in the
frontend over transcripts; TTS replies use Windows speechSynthesis."""
from __future__ import annotations

import importlib.util
import io
import os
import threading
import time
from pathlib import Path


def _has(module: str) -> bool:
    return importlib.util.find_spec(module) is not None


def resolve_stt_model(config: dict | None = None) -> str:
    """English-only base.en default; legacy saved "base" maps to it (v2.0.3)."""
    name = str((config or {}).get("voice", {}).get("stt_model") or "base.en").strip()
    return "base.en" if name == "base" else name


def voice_status(config: dict | None = None, stt_ready: bool = False,
                 stt_downloaded: bool = False) -> dict:
    stt = _has("faster_whisper")
    stt_model = resolve_stt_model(config)
    tts = _has("piper")
    wake = _has("openwakeword")
    audio = _has("sounddevice")
    return {
        "stt": {"available": stt, "engine": "faster-whisper", "model": stt_model,
                "ready": bool(stt and stt_ready), "downloaded": bool(stt_downloaded),
                "detail": ("ready" if stt_ready else
                           "bundled; speech model downloads on first use (~140MB)"
                           if stt else "faster-whisper not installed in this build.")},
        "tts": {"available": tts, "engine": "piper",
                "detail": "ready" if tts else "Install piper-tts (requirements-optional.txt)."},
        "wake_word": {"available": True, "engine": "transcript-match",
                      "word": (config or {}).get("voice", {}).get("wake_word", "Jarvis"),
                      "detail": "say the wake word after clicking the mic once"},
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

    def _model_dir(self) -> Path:
        d = Path(self.config_store.data_dir) / "models" / "whisper"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _model_downloaded(self) -> bool:
        """True only if the *resolved* model is cached (an old "base" cache
        does not count for base.en, which downloads once on first mic use)."""
        try:
            name = resolve_stt_model(self.config_store.get())
            return any(name in entry.name for entry in self._model_dir().iterdir())
        except Exception:
            return False

    def status(self) -> dict:
        return voice_status(self.config_store.get(),
                            stt_ready=self._stt_model is not None,
                            stt_downloaded=self._model_downloaded())

    def _ensure_model(self):
        """Load (downloading on first use) the whisper model. Caller holds lock."""
        if self._stt_model is not None:
            return self._stt_model
        from faster_whisper import WhisperModel  # type: ignore

        model_name = resolve_stt_model(self.config_store.get())
        if not self._model_downloaded():
            self.logger.info(
                "Downloading speech model '%s' (~140MB) to %s — first use only",
                model_name, self._model_dir())
        cpu_threads = max(2, (os.cpu_count() or 4) // 2)
        self._stt_model = WhisperModel(
            model_name, device="cpu", compute_type="int8",
            cpu_threads=cpu_threads, num_workers=1,
            download_root=str(self._model_dir()))
        self.logger.info("Speech model '%s' ready", model_name)
        return self._stt_model

    def warmup(self) -> dict:
        """Preload/download the STT model so first utterance is fast."""
        if not _has("faster_whisper"):
            return {"success": False, "reason": "Speech-to-text unavailable: faster-whisper is not installed."}
        try:
            with self._stt_lock:
                self._ensure_model()
            return {"success": True, **self.status()["stt"]}
        except Exception as exc:  # noqa: BLE001
            self.logger.exception("speech model warmup failed")
            return {"success": False, "reason": f"Speech model failed to load: {exc}"}

    def preload_background(self) -> None:
        """Warm the STT model in a daemon thread at backend startup so the
        first voice command doesn't pay model-load latency. Only when the
        model is already downloaded — a fresh install/upgrade downloads it
        on first mic use instead of silently at startup. Never blocks
        startup or /health."""
        if not _has("faster_whisper") or self._stt_model is not None:
            return
        if not self._model_downloaded():
            self.logger.info("Speech model not downloaded yet; will load on first mic use")
            return
        def _load() -> None:
            try:
                self.warmup()
                self.logger.info("Speech model preloaded in background")
            except Exception:  # noqa: BLE001 - warmup already logs
                pass
        threading.Thread(target=_load, name="jarvis-stt-preload", daemon=True).start()

    def transcribe(self, wav_bytes: bytes) -> dict:
        if not _has("faster_whisper"):
            return {"success": False, "reason": "Speech-to-text unavailable: faster-whisper is not installed."}
        if not wav_bytes:
            return {"success": False, "reason": "Empty audio upload."}
        try:
            cfg = self.config_store.get().get("voice", {})
            started = time.perf_counter()
            with self._stt_lock:
                model = self._ensure_model()
                segments, info = model.transcribe(
                    io.BytesIO(wav_bytes),
                    language=cfg.get("language") or "en",
                    vad_filter=True,
                    beam_size=1,
                    condition_on_previous_text=False,
                )
                text = "".join(seg.text for seg in segments).strip()
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            audio_s = float(getattr(info, "duration", 0.0) or 0.0)
            self.logger.info("Transcribed %.1fs audio in %dms", audio_s, elapsed_ms)
            return {"success": True, "text": text,
                    "language": getattr(info, "language", None),
                    "transcribe_ms": elapsed_ms, "audio_seconds": round(audio_s, 2)}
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
