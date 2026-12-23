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
    """Urdu/mix needs a multilingual model: English-only *.en models
    cannot hear Urdu, so they map to multilingual "small" (v2.1.0)."""
    from .i18n import reply_language
    name = str((config or {}).get("voice", {}).get("stt_model") or "small").strip()
    if name == "base":
        name = "base.en"
    if reply_language(config) in ("ur", "mix") and name.endswith(".en"):
        return "small"
    return name


STT_MODELS = {
    "small": {"label": "Urdu + English (small multilingual)", "size_mb": 460},
    "base": {"label": "Urdu + English fast (base multilingual)", "size_mb": 140},
    "base.en": {"label": "English fast (base.en)", "size_mb": 140},
    "small.en": {"label": "English accurate (small.en)", "size_mb": 460},
}


def build_initial_prompt(config: dict | None = None) -> str:
    """Domain-biased prompt so whisper favours command vocabulary and
    contact names (helps accented speech: 'Jarvis', 'chess.com', names)."""
    words = ("Jarvis, open Chrome, YouTube, WhatsApp, chess.com, play, call, "
             "message, email, weather in Lahore, volume, screenshot, "
             "Visual Studio Code, Spotify, Gmail, reminder, timer, "
             "remember, shutdown, lock my computer, kholo, band karo, "
             "chalao, bhejo, parho, likho, batao, alarm lagao, "
             "meeting lagao, mouse ghumao, scroll karo, "
             "کھولو، بند کرو، چلاؤ، بھیجو، پڑھو، لکھو، بتاؤ")
    contacts = (config or {}).get("contacts") or []
    names = [str(c.get("name", "")).strip() for c in contacts
             if isinstance(c, dict) and str(c.get("name", "")).strip()]
    if names:
        words += ", " + ", ".join(names[:20])
    return f"Voice commands for a desktop assistant: {words}."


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
                "models": STT_MODELS,
                "detail": ("ready" if stt_ready else
                           f"bundled; speech model downloads on first use "
                           f"(~{STT_MODELS.get(stt_model, {}).get('size_mb', 140)}MB)"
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
        self._stt_model_name: str | None = None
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
        """Load (downloading on first use) the whisper model. Caller holds lock.
        Reloads if the configured model changed (Fast <-> Accurate switch)."""
        wanted = resolve_stt_model(self.config_store.get())
        if self._stt_model is not None and self._stt_model_name == wanted:
            return self._stt_model
        from faster_whisper import WhisperModel  # type: ignore

        model_name = wanted
        if not self._model_downloaded():
            size = STT_MODELS.get(model_name, {}).get("size_mb", 140)
            self.logger.info(
                "Downloading speech model '%s' (~%dMB) to %s — first use only",
                model_name, size, self._model_dir())
        cpu_threads = max(2, (os.cpu_count() or 4) // 2)
        self._stt_model = WhisperModel(
            model_name, device="cpu", compute_type="int8",
            cpu_threads=cpu_threads, num_workers=1,
            download_root=str(self._model_dir()))
        self._stt_model_name = model_name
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
                model_name = resolve_stt_model(self.config_store.get())
                from .i18n import reply_language
                lang_cfg = str(cfg.get("language") or "auto").lower()
                # Urdu/mix: auto-detect ur/en per utterance (None = detect).
                stt_language = None if (
                    lang_cfg in ("auto", "ur", "mix", "urdu")
                    or reply_language(self.config_store.get()) in ("ur", "mix")
                ) else "en"
                segments, info = model.transcribe(
                    io.BytesIO(wav_bytes),
                    language=stt_language,
                    initial_prompt=build_initial_prompt(self.config_store.get()),
                    temperature=0,
                    # beam 5 on base.en (accuracy, still fast on 8 cores);
                    # beam 3 on heavier small.en to bound latency.
                    beam_size=3 if model_name.startswith("small") else 5,
                    vad_filter=True,
                    vad_parameters={"min_silence_duration_ms": 400},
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

    # -- Piper human voice (British male) -----------------------------------
    PIPER_VOICES = {
        "en_GB-alan-medium": "https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_GB/alan/medium/en_GB-alan-medium.onnx",
        "en_GB-ryan-high": "https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_GB/ryan/high/en_GB-ryan-high.onnx",
        "en_GB-jenny_dioco-medium": "https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_GB/jenny_dioco/medium/en_GB-jenny_dioco-medium.onnx",
        # Offline Urdu voices (verified in rhasspy/piper-voices ur/ur_PK).
        "ur_PK-fasih-medium": "https://huggingface.co/rhasspy/piper-voices/resolve/main/ur/ur_PK/fasih/medium/ur_PK-fasih-medium.onnx",
        "ur_PK-aegis_female-medium": "https://huggingface.co/rhasspy/piper-voices/resolve/main/ur/ur_PK/aegis_female/medium/ur_PK-aegis_female-medium.onnx",
    }

    def piper_voice_path(self, name: str | None = None) -> Path:
        cfg = self.config_store.get().get("voice", {})
        voice_name = name or cfg.get("piper_voice") or "en_GB-alan-medium"
        return Path(self.config_store.data_dir) / "voices" / f"{voice_name}.onnx"

    def urdu_voice_path(self) -> Path:
        cfg = self.config_store.get().get("voice", {})
        return self.piper_voice_path(cfg.get("urdu_voice") or "ur_PK-fasih-medium")

    def piper_status(self) -> dict:
        path = self.piper_voice_path()
        urdu = self.urdu_voice_path()
        voices = {name: self.piper_voice_path(name).exists()
                  for name in self.PIPER_VOICES}
        return {"available": _has("piper"), "engine": "piper",
                "voice": path.stem, "downloaded": path.exists(),
                "urdu_voice": urdu.stem, "urdu_downloaded": urdu.exists(),
                "voices": voices,
                "any_downloaded": any(voices.values()),
                "detail": ("ready" if path.exists() and _has("piper") else
                           "download a voice in Settings, Voice"
                           if _has("piper") else "piper-tts not in this build")}

    async def download_piper_voice(self, progress=None,
                                   voice_name: str | None = None) -> dict:
        """Download a Piper voice (.onnx + .onnx.json) with progress."""
        import httpx
        path = self.piper_voice_path(voice_name)
        url = self.PIPER_VOICES.get(path.stem)
        if not url:
            return {"success": False, "reason": f"Unknown voice {path.stem}"}
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            async with httpx.AsyncClient(timeout=1800.0, follow_redirects=True) as client:
                for suffix in ("", ".json"):
                    dest = Path(str(path) + suffix)
                    if dest.exists() and dest.stat().st_size > 1000:
                        continue
                    async with client.stream("GET", url + suffix) as resp:
                        resp.raise_for_status()
                        total = int(resp.headers.get("content-length") or 0)
                        done = 0
                        with open(dest, "wb") as fh:
                            async for chunk in resp.aiter_bytes(262144):
                                fh.write(chunk)
                                done += len(chunk)
                                if progress and total:
                                    progress(round(100 * done / total, 1))
            cfg = self.config_store.get().get("voice", {})
            patch = {"voice": {**cfg}}
            if path.stem.startswith("ur_"):
                patch["voice"]["urdu_voice"] = path.stem
            else:
                patch["voice"]["piper_voice"] = path.stem
                patch["voice"]["tts_model_path"] = str(path)
            self.config_store.update(patch)
            return {"success": True, **self.piper_status()}
        except Exception as exc:  # noqa: BLE001
            self.logger.exception("piper voice download failed")
            return {"success": False, "reason": f"Voice download failed: {exc}"}

    def _edge_speak(self, text: str, voice: str) -> bytes | None:
        """Free Microsoft Edge TTS (no API key/credits; needs internet).
        Urdu: ur-PK-AsadNeural. Offline fallback is Piper."""
        if not _has("edge_tts"):
            return None
        try:
            import asyncio
            import tempfile

            import edge_tts

            async def _run(path: str):
                await edge_tts.Communicate(text, voice).save(path)

            with tempfile.NamedTemporaryFile(suffix=".mp3",
                                             delete=False) as fh:
                tmp = fh.name
            asyncio.run(_run(tmp))
            data = Path(tmp).read_bytes()
            Path(tmp).unlink(missing_ok=True)
            return data or None
        except Exception as exc:  # noqa: BLE001
            self.logger.info("edge-tts unavailable (%s) — Piper fallback", exc)
            return None

    def speak(self, text: str) -> tuple[bytes | None, dict]:
        """Return (audio_bytes, status). None when TTS unavailable.
        Urdu: offline Piper ur_PK if downloaded, else free edge-tts
        ur-PK-AsadNeural (internet), else British Piper/Windows."""
        cfg0 = self.config_store.get().get("voice", {})
        from .i18n import reply_language
        import re as _re0
        wants_urdu0 = bool(_re0.search(r"[\u0600-\u06FF]", text)) or \
            reply_language(self.config_store.get()) in ("ur", "mix")
        if wants_urdu0 and not self.urdu_voice_path().exists():
            audio = self._edge_speak(
                text, cfg0.get("edge_urdu_voice") or "ur-PK-AsadNeural")
            if audio:
                return audio, {"success": True, "engine": "edge-tts-free"}
        if not _has("piper"):
            return None, {"success": False, "reason": "Text-to-speech unavailable: piper-tts is not installed."}
        cfg = self.config_store.get().get("voice", {})
        # Urdu script (or Urdu mode) -> offline Urdu Piper voice when
        # downloaded; Roman Urdu/English -> British voice. Fall back to
        # whichever voice exists so speech never silently dies.
        import re as _re
        from .i18n import reply_language
        wants_urdu = bool(_re.search(r"[\u0600-\u06FF]", text)) or \
            reply_language(self.config_store.get()) == "ur"
        urdu_path = self.urdu_voice_path()
        english_path = Path(cfg.get("tts_model_path")
                            or str(self.piper_voice_path()))
        if wants_urdu and urdu_path.exists():
            model_path = str(urdu_path)
        elif english_path.exists():
            model_path = str(english_path)
        elif urdu_path.exists():
            model_path = str(urdu_path)
        else:
            return None, {"success": False,
                          "reason": "Piper voice not downloaded yet — Settings, Voice, "
                                    "Download voice (British / Urdu)."}
        try:
            import wave

            from piper.voice import PiperVoice  # type: ignore

            voice = PiperVoice.load(model_path)
            buf = io.BytesIO()
            rate = float(cfg.get("rate") or 1.02)
            length_scale = max(0.5, min(2.0, 1.0 / rate))  # rate>1 = faster
            try:
                from piper.config import SynthesisConfig
                syn = SynthesisConfig(length_scale=length_scale)
                with wave.open(buf, "wb") as wav_file:
                    voice.synthesize_wav(text, wav_file, syn_config=syn)
            except Exception:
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
