"""Screen awareness (opt-in, local-only): capture via mss, OCR via
tesseract if present, optional moondream vision model via Ollama.
Screenshots never leave the machine; temp captures deleted after analysis."""
from __future__ import annotations

import base64
import hashlib
import io
import threading
import time
from pathlib import Path


class ScreenService:
    def __init__(self, config_store, hub, ollama, logger):
        self.config_store, self.hub = config_store, hub
        self.ollama, self.logger = ollama, logger
        self._watch_thread: threading.Thread | None = None
        self._watch_stop = threading.Event()
        self._last_hash = ""
        # Continuous context (v2.1.0): latest OCR + when, so JARVIS
        # understands what the user is working on. Local-only, in RAM.
        self.context_text = ""
        self.context_at = 0.0

    def _cfg(self) -> dict:
        return self.config_store.get().get("screen", {})

    def enabled(self) -> bool:
        return bool(self._cfg().get("watch_enabled"))

    def capture_png(self) -> bytes | None:
        try:
            import mss
            import mss.tools
            with mss.mss() as sct:
                monitor = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
                shot = sct.grab(monitor)
                return mss.tools.to_png(shot.rgb, shot.size)
        except Exception as exc:  # noqa: BLE001
            self.logger.warning("screen capture failed: %s", exc)
            return None

    def ocr_text(self, png: bytes) -> str:
        try:
            import pytesseract
            from PIL import Image
            return pytesseract.image_to_string(Image.open(io.BytesIO(png))).strip()
        except Exception:
            return ""

    def context(self) -> dict:
        return {"text": self.context_text[:2000],
                "age_seconds": (time.time() - self.context_at)
                if self.context_at else None,
                "watching": self.enabled()}

    async def describe(self, question: str = "") -> dict:
        png = self.capture_png()
        if not png:
            return {"success": False,
                    "reason": "I couldn't capture the screen, Sir. Screen capture "
                              "may be blocked or unavailable on this system."}
        ocr = self.ocr_text(png)
        vision_reply = ""
        status = await self.ollama.status()
        models = status.get("models") or []
        vision_model = next((m for m in models if "moondream" in m or "llava" in m), None)
        if vision_model:
            prompt = question or "Describe what is on this screen briefly. Read any error messages exactly."
            result = await self.ollama.generate_with_image(
                vision_model, prompt, base64.b64encode(png).decode())
            if result.get("success"):
                vision_reply = result["reply"]
        # Delete temp capture (we never wrote it to disk; drop reference).
        del png
        parts = []
        if vision_reply:
            parts.append(vision_reply)
        if ocr:
            snippet = ocr[:1200]
            parts.append(f"Text I can read on screen:\n{snippet}")
        if not parts:
            return {"success": False,
                    "reason": "I captured the screen but couldn't read it, Sir. "
                              "Install the vision model in Settings, AI (moondream, ~1.7GB) "
                              "or Tesseract OCR for screen reading."}
        return {"success": True, "reply": "\n\n".join(parts),
                "ocr_chars": len(ocr), "vision": bool(vision_reply)}

    # -- watch mode -----------------------------------------------------------
    def start_watch(self):
        if self._watch_thread and self._watch_thread.is_alive():
            return
        self._watch_stop.clear()
        self._watch_thread = threading.Thread(target=self._watch_loop,
                                              name="jarvis-screen-watch", daemon=True)
        self._watch_thread.start()
        self.logger.info("Screen Watch ON (local-only)")

    def stop_watch(self):
        self._watch_stop.set()
        self.logger.info("Screen Watch OFF")

    def _watch_loop(self):
        keywords = ("error", "failed", "exception", "not responding",
                    "meeting starts", "reminder", "update available")
        while not self._watch_stop.is_set():
            interval = int(self._cfg().get("watch_interval_seconds", 30))
            if not self.enabled():
                break
            png = self.capture_png()
            if png:
                digest = hashlib.md5(png[::997]).hexdigest()  # cheap change check
                if digest != self._last_hash:
                    self._last_hash = digest
                    raw_ocr = self.ocr_text(png)
                    if raw_ocr:
                        self.context_text = raw_ocr
                        self.context_at = time.time()
                    ocr = raw_ocr.lower()
                    hits = [k for k in keywords if k in ocr]
                    if hits:
                        self.hub.publish("log", {
                            "level": "warn",
                            "message": f"👁 Screen Watch noticed: {', '.join(hits)} on screen. "
                                       "Ask 'what's on my screen' for details."})
                        self.hub.publish("agent_progress", {
                            "message": f"I notice something on your screen, Sir: {hits[0]}. "
                                       "Ask me to read it if you like.",
                            "speak": False, "task": "screen-watch"})
                del png
            self._watch_stop.wait(max(10, interval))
