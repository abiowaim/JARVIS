"""Free local image generation/editing (v2.1.0) — no API key, no credits.

Generation: Stable Diffusion Turbo via diffusers+torch CPU when the
runtime is bundled; the model itself downloads once with explicit user
consent (~2.5GB) into the data dir. Honest CPU timing: 1-3 minutes.
Basic edits (crop/resize/filter/text/watermark) work offline via PIL
with no model at all. AI edit = img2img with the same local model.
Video generation is NOT included (needs a cloud service) — said plainly.
"""
from __future__ import annotations

import importlib.util
import time
from pathlib import Path

MODEL_ID = "stabilityai/sd-turbo"
MODEL_SIZE_GB = 2.5


def _has(module: str) -> bool:
    return importlib.util.find_spec(module) is not None


def pictures_dir() -> Path:
    folder = Path.home() / "Pictures" / "JARVIS"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


class ImageService:
    def __init__(self, config_store, hub, logger):
        self.config_store, self.hub, self.logger = config_store, hub, logger
        self._pipe = None
        self.last_image: Path | None = None

    def model_dir(self) -> Path:
        return Path(self.config_store.data_dir) / "models" / "sd-turbo"

    def status(self) -> dict:
        return {
            "runtime_available": _has("diffusers") and _has("torch"),
            "model_downloaded": (self.model_dir() / "model_index.json").exists(),
            "model": MODEL_ID, "model_size_gb": MODEL_SIZE_GB,
            "free": True,
            "detail": ("ready — CPU par 1-3 minute lag sakte hain"
                       if self.model_dir().exists()
                       else "model ek dafa download hoga (~2.5GB, free, "
                            "koi API key nahi)"),
        }

    def download_model(self, progress=None) -> dict:
        """Consent-gated one-time model download (user clicked / said yes)."""
        try:
            from huggingface_hub import snapshot_download
            self.model_dir().mkdir(parents=True, exist_ok=True)
            snapshot_download(MODEL_ID, local_dir=str(self.model_dir()))
            if progress:
                progress(100)
            return {"success": True, **self.status()}
        except Exception as exc:  # noqa: BLE001
            self.logger.exception("image model download failed")
            return {"success": False,
                    "reason": f"Image model download fail: {exc}. "
                              "Internet check karke dobara try karein."}

    def _load_pipe(self, img2img: bool = False):
        if self._pipe is not None and not img2img:
            return self._pipe
        import torch
        if img2img:
            from diffusers import AutoPipelineForImage2Image
            pipe = AutoPipelineForImage2Image.from_pretrained(
                str(self.model_dir()), torch_dtype=torch.float32)
        else:
            from diffusers import AutoPipelineForText2Image
            pipe = AutoPipelineForText2Image.from_pretrained(
                str(self.model_dir()), torch_dtype=torch.float32)
        pipe = pipe.to("cpu")
        if not img2img:
            self._pipe = pipe
        return pipe

    def generate(self, prompt: str) -> dict:
        status = self.status()
        if not status["runtime_available"]:
            return {"success": False, "needs_setup": True,
                    "reason": "Image runtime is build mein nahi hai, Sir. "
                              "Settings, AI, Image section dekhein — "
                              "koi API key nahi chahiye, sab free/local hai."}
        if not status["model_downloaded"]:
            return {"success": False, "needs_download": True,
                    "reason": "Tasveer banane ke liye ek dafa free model "
                              "download hoga (~2.5GB, koi API key/credit "
                              "nahi). 'image model download karo' bolein ya "
                              "Settings, AI se download karein."}
        try:
            self.hub.publish("agent_progress", {
                "message": "Tasveer ban rahi hai — CPU par 1-3 minute…",
                "speak": True, "task": "image"})
            pipe = self._load_pipe()
            image = pipe(prompt=prompt, num_inference_steps=4,
                         guidance_scale=0.0).images[0]
            path = pictures_dir() / f"jarvis-{int(time.time())}.png"
            image.save(path)
            self.last_image = path
            return {"success": True, "path": str(path), "prompt": prompt}
        except Exception as exc:  # noqa: BLE001
            self.logger.exception("image generation failed")
            return {"success": False, "reason": f"Tasveer nahi bani: {exc}"}

    def ai_edit(self, instruction: str, source: Path | None = None) -> dict:
        src = source or self.last_image
        if not src or not Path(src).exists():
            return {"success": False,
                    "reason": "Pehle tasveer banayein ya file ka naam bolein, Sir."}
        status = self.status()
        if not status["runtime_available"] or not status["model_downloaded"]:
            return {"success": False, "needs_download": True,
                    "reason": "AI edit ke liye wahi free local model chahiye "
                              "(~2.5GB ek dafa). Basic edit (crop/filter/text) "
                              "abhi bhi ho sakta hai — bolein 'filter lagao'."}
        try:
            from PIL import Image
            pipe = self._load_pipe(img2img=True)
            init = Image.open(src).convert("RGB").resize((512, 512))
            image = pipe(prompt=instruction, image=init,
                         num_inference_steps=4, guidance_scale=0.0,
                         strength=0.6).images[0]
            path = pictures_dir() / f"jarvis-edit-{int(time.time())}.png"
            image.save(path)
            self.last_image = path
            return {"success": True, "path": str(path)}
        except Exception as exc:  # noqa: BLE001
            self.logger.exception("image ai edit failed")
            return {"success": False, "reason": f"Edit nahi hua: {exc}"}

    # -- basic local edits (PIL, no model, instant) -------------------------
    def basic_edit(self, action: str, source: Path | None = None,
                   text: str = "", size: tuple[int, int] | None = None) -> dict:
        src = source or self.last_image
        if not src or not Path(src).exists():
            return {"success": False,
                    "reason": "Pehle tasveer banayein ya file ka naam bolein, Sir."}
        try:
            from PIL import Image, ImageDraw, ImageFilter, ImageOps
            image = Image.open(src).convert("RGB")
            act = action.lower()
            if act in ("grayscale", "black and white", "bw"):
                image = ImageOps.grayscale(image).convert("RGB")
            elif act in ("blur",):
                image = image.filter(ImageFilter.GaussianBlur(4))
            elif act in ("sharpen",):
                image = image.filter(ImageFilter.SHARPEN)
            elif act in ("sepia", "vintage"):
                gray = ImageOps.grayscale(image)
                image = ImageOps.colorize(gray, black="#3b2a1a",
                                          white="#f4e4c1")
            elif act in ("resize",) and size:
                image = image.resize(size)
            elif act in ("crop", "square crop"):
                w, h = image.size
                side = min(w, h)
                image = image.crop(((w - side) // 2, (h - side) // 2,
                                    (w + side) // 2, (h + side) // 2))
            elif act in ("rotate",):
                image = image.rotate(-90, expand=True)
            elif act in ("flip",):
                image = ImageOps.mirror(image)
            elif act in ("text", "watermark", "caption"):
                draw = ImageDraw.Draw(image)
                label = text or "Hajvery Skills Institute"
                draw.rectangle([0, image.height - 44, image.width,
                                image.height], fill=(3, 11, 22))
                draw.text((14, image.height - 32), label,
                          fill=(0, 240, 255))
            else:
                return {"success": False,
                        "reason": f"Basic edit '{action}' nahi samjha, Sir. "
                                  "Crop, resize, blur, grayscale, sepia, "
                                  "rotate, flip, text/watermark try karein."}
            path = pictures_dir() / f"jarvis-{act}-{int(time.time())}.png"
            image.save(path)
            self.last_image = path
            return {"success": True, "path": str(path), "action": act}
        except Exception as exc:  # noqa: BLE001
            self.logger.exception("basic image edit failed")
            return {"success": False, "reason": f"Edit nahi hua: {exc}"}
