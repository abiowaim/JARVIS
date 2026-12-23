"""Real desktop control: mouse, keyboard, screenshots, OCR/vision locate.

This is the layer that lets JARVIS actually *interact* with the user's
mouse and screen (the user reported: "it can't interact with my mouse
and with my screen"):

* **Mouse / keyboard** via PyAutoGUI — smooth, *visible* cursor tween
  (ease-in-out, so the user can see where JARVIS is going), click /
  double-click / right-click / drag / scroll, typing and hotkeys.
* **Screenshots** via mss (fast, multi-monitor aware), falling back to
  PyAutoGUI/Pillow capture when mss is unavailable.
* **Locate** — OCR first (pytesseract ``image_to_data`` word boxes,
  when the Tesseract binary is installed), then an optional vision
  fallback callable supplied by the caller (e.g. a moondream/llava
  grounding prompt).  Vision results may be normalised 0-1000 (the
  usual vision-model convention), 0-1 fractions, or raw pixels; all
  are handled.
* **DPI / coordinate scaling** — screenshot pixels are mapped to
  screen points (``scale_point``) so a 150%-scaled Windows display
  still clicks the right place.  On Windows we also ask for
  per-monitor DPI awareness via ctypes (guarded, best-effort) so
  PyAutoGUI coordinates and mss pixels agree in the first place.

Safety
------
* ``pyautogui.FAILSAFE`` is always forced ON: slamming the mouse into
  a screen corner aborts the action (``FailSafeException`` is caught
  and reported, never propagated as a crash).  Targets are clamped a
  couple of pixels away from the corners so JARVIS never trips its
  own failsafe.
* ``stop()`` sets an emergency-stop event checked between every tween
  step and before every action; actions refuse to run until
  ``resume()`` / ``clear_stop()`` is called.
* ``type_text(..., sensitive=True)`` always refuses, and text that
  looks like a labelled secret (``password: ...``, ``otp=123456``)
  is refused too.  Typed text is never written to the log (only its
  length).  Confirming ordinary typing with the user is the caller's
  job (commands/agent layer), as is the privacy/full-control gate.
* Every action is logged via the logger and ``hub.publish("log", ...)``.

Nothing here imports a GUI library at module load: pyautogui / mss /
pytesseract / PIL are imported lazily per call, so the module (and its
pure coordinate/OCR helpers) import and test fine on headless Linux.
All action methods return plain dicts ``{"success": bool, ...}`` with
a human-readable ``reason`` on failure, matching the rest of the
backend; they do not raise for unavailable hardware/deps.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import inspect
import io
import math
import os
import re
import shutil
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

IS_WINDOWS = sys.platform == "win32" or os.name == "nt"

# Text that must never be typed even if a caller forgets sensitive=True:
# a labelled secret value ("password: hunter2", "otp=123456", ...).
# The bare word "password" in ordinary prose is fine — the caller
# confirms normal typing; this only blocks credential-shaped payloads.
_SECRET_LABEL_RE = re.compile(
    r"(?i)\b(password|passwd|pwd|otp|one[\s-]?time\s+(?:code|password|pin)|"
    r"verification\s+code|security\s+code|pin\s*code|api[\s_-]?key|secret|token)"
    r"\s*[:=]\s*\S+"
)

_KEY_ALIASES = {
    "return": "enter", "esc": "escape", "del": "delete",
    "ins": "insert", "pgup": "pageup", "pgdn": "pagedown",
    "page_down": "pagedown", "page_up": "pageup",
    "win": "winleft", "windows": "winleft", "cmd": "winleft",
    "command": "winleft", "super": "winleft",
    "control": "ctrl", "ctl": "ctrl", "option": "alt",
    "spacebar": "space", " ": "space",
}


# --------------------------------------------------------------------------
# Pure coordinate helpers (unit-testable, no display needed)
# --------------------------------------------------------------------------

def clamp_point(x: float, y: float, width: int, height: int,
                margin: int = 2) -> tuple[int, int]:
    """Clamp (x, y) inside a width x height screen, ``margin`` px from
    the edges so a target never lands in a PyAutoGUI failsafe corner."""
    if width <= 0 or height <= 0:
        return int(round(x)), int(round(y))
    lo_x, hi_x = margin, max(margin, width - 1 - margin)
    lo_y, hi_y = margin, max(margin, height - 1 - margin)
    return (int(round(min(max(x, lo_x), hi_x))),
            int(round(min(max(y, lo_y), hi_y))))


def scale_point(x: float, y: float, shot_w: int, shot_h: int,
                screen_w: int, screen_h: int) -> tuple[int, int]:
    """Map a point in screenshot pixels to screen points.

    Identity when the sizes match (the common case once DPI awareness
    is on); otherwise linear scaling — e.g. a 2880x1620 capture of a
    1920x1080 logical desktop at 150% scaling maps (1440, 810) to
    (960, 540).  Degenerate sizes return the point unchanged."""
    if shot_w <= 0 or shot_h <= 0 or screen_w <= 0 or screen_h <= 0:
        return int(round(x)), int(round(y))
    return (int(round(x * screen_w / shot_w)),
            int(round(y * screen_h / shot_h)))


def normalized_to_pixels(nx: float, ny: float, width: int, height: int,
                         scale: float = 1000.0) -> tuple[int, int]:
    """Map normalised coordinates to pixels.  ``scale=1000`` is the
    vision-model convention (0-1000 across the image); ``scale=1.0``
    is a 0-1 fraction.  Values are clamped into range."""
    if scale <= 0:
        scale = 1000.0
    fx = min(max(nx / scale, 0.0), 1.0)
    fy = min(max(ny / scale, 0.0), 1.0)
    return (min(int(round(fx * width)), max(width - 1, 0)),
            min(int(round(fy * height)), max(height - 1, 0)))


def tween_points(start: tuple[float, float], end: tuple[float, float],
                 steps: int) -> list[tuple[int, int]]:
    """Ease-in-out (cubic) path from ``start`` to ``end`` inclusive.

    ``steps`` is the number of intermediate positions emitted; the
    final point is always exactly ``end``.  Slow-fast-slow motion
    reads as a deliberate, visible cursor move rather than a teleport
    or a robotic straight-line slide."""
    steps = max(1, int(steps))
    sx, sy = float(start[0]), float(start[1])
    ex, ey = float(end[0]), float(end[1])
    points: list[tuple[int, int]] = []
    for i in range(1, steps + 1):
        t = i / steps
        eased = 4 * t ** 3 if t < 0.5 else 1 - ((-2 * t + 2) ** 3) / 2
        points.append((int(round(sx + (ex - sx) * eased)),
                       int(round(sy + (ey - sy) * eased))))
    points[-1] = (int(round(ex)), int(round(ey)))
    return points


def _norm_word(word: Any) -> str:
    """Casefold + strip surrounding punctuation for OCR matching."""
    return re.sub(r"^[^\w]+|[^\w]+$", "", str(word or "")).casefold()


def _ocr_rows(data: Any) -> list[dict]:
    """Normalise pytesseract ``image_to_data`` output to row dicts.

    Accepts the DICT form (parallel lists: text/left/top/width/height/
    conf[/block_num/par_num/line_num]) or a list of row dicts."""
    rows: list[dict] = []
    if isinstance(data, dict):
        texts = data.get("text") or []
        for i, text in enumerate(texts):
            row = {"text": text}
            for key in ("left", "top", "width", "height", "conf",
                        "block_num", "par_num", "line_num"):
                col = data.get(key) or []
                row[key] = col[i] if i < len(col) else None
            rows.append(row)
    elif isinstance(data, (list, tuple)):
        rows = [dict(r) for r in data if isinstance(r, dict)]
    out = []
    for row in rows:
        if not _norm_word(row.get("text")):
            continue
        try:
            conf = float(row.get("conf", -1))
        except (TypeError, ValueError):
            conf = -1.0
        out.append({
            "text": str(row.get("text")),
            "norm": _norm_word(row.get("text")),
            "left": float(row.get("left") or 0),
            "top": float(row.get("top") or 0),
            "width": float(row.get("width") or 0),
            "height": float(row.get("height") or 0),
            "conf": conf,
            "line": (row.get("block_num"), row.get("par_num"),
                     row.get("line_num")),
        })
    return out


def find_text_in_ocr_data(data: Any, target: str) -> Optional[tuple[int, int, float]]:
    """Find ``target`` in OCR word-box data.  Pure / testable.

    Returns ``(center_x, center_y, confidence_0_to_1)`` in screenshot
    pixels, or None.  Matching, best first:

    1. exact multi-word phrase across consecutive words on one line
       (e.g. "Sign in" over two OCR boxes) — centre of the union box;
    2. exact single word;
    3. single word containing the target (or vice versa) as substring.

    Within a tier, highest OCR confidence wins.  Confidence is the
    mean word confidence / 100, clamped to 0..1 (tesseract reports
    -1 for non-word rows; those count as 0)."""
    words = [_norm_word(w) for w in str(target or "").split()]
    words = [w for w in words if w]
    if not words:
        return None
    rows = _ocr_rows(data)
    if not rows:
        return None

    def result(group: list[dict]) -> tuple[int, int, float]:
        left = min(r["left"] for r in group)
        top = min(r["top"] for r in group)
        right = max(r["left"] + r["width"] for r in group)
        bottom = max(r["top"] + r["height"] for r in group)
        confs = [max(r["conf"], 0.0) for r in group]
        conf = min(max(sum(confs) / len(confs) / 100.0, 0.0), 1.0)
        return (int(round((left + right) / 2)),
                int(round((top + bottom) / 2)), round(conf, 3))

    def score(group: list[dict]) -> float:
        return sum(max(r["conf"], 0.0) for r in group) / len(group)

    # 1) exact phrase across consecutive same-line words.
    if len(words) > 1:
        best: Optional[list[dict]] = None
        for i in range(len(rows) - len(words) + 1):
            group = rows[i:i + len(words)]
            if [r["norm"] for r in group] != words:
                continue
            lines = {r["line"] for r in group}
            if len(lines) > 1 and (None, None, None) not in lines:
                continue  # phrase must sit on one OCR line
            if best is None or score(group) > score(best):
                best = group
        if best:
            return result(best)

    joined = " ".join(words)
    # 2) exact single word (also covers a one-word target).
    exact = [r for r in rows if r["norm"] == joined]
    if exact:
        return result([max(exact, key=lambda r: r["conf"])])
    # 3) substring either way (OCR merged/split the word).
    fuzzy = [r for r in rows
             if joined in r["norm"] or (len(r["norm"]) >= 3 and r["norm"] in joined)]
    if fuzzy:
        return result([max(fuzzy, key=lambda r: r["conf"])])
    return None


def _enable_dpi_awareness() -> bool:
    """Best-effort per-monitor DPI awareness on Windows (guarded).

    Without it, a DPI-unaware process sees a virtualised 96-DPI
    coordinate space while mss captures physical pixels, so clicks
    land offset on scaled displays.  Returns True if a call
    succeeded; harmless no-op elsewhere.  Must run before windows /
    capture are created to fully take effect — the backend creates
    neither at import, so controller construction is early enough."""
    if not IS_WINDOWS:
        return False
    try:
        import ctypes
        try:  # Windows 8.1+: PROCESS_PER_MONITOR_DPI_AWARE = 2
            return ctypes.windll.shcore.SetProcessDpiAwareness(2) == 0  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001 - fall through to the older API
            return bool(ctypes.windll.user32.SetProcessDPIAware())  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001 - never let DPI setup break control
        return False


def _normalize_key(key: Any) -> str:
    k = str(key or "").strip().lower()
    return _KEY_ALIASES.get(k, k.replace(" ", ""))


# --------------------------------------------------------------------------
# Controller
# --------------------------------------------------------------------------

class DesktopController:
    """Mouse/keyboard/screen control for the local desktop.

    Parameters
    ----------
    logger:         stdlib-style logger (info/warning/...).
    hub:            optional EventHub; actions publish ``"log"`` events
                    ``{"level": ..., "message": ...}`` like the rest
                    of the backend.
    config_store:   optional ConfigStore; only read for optional
                    ``desktop`` tuning (``move_duration``,
                    ``typing_interval``).  Permission gating
                    (privacy/full-control) is the caller's job.
    vision_locator: optional callable ``(description, png_b64) ->
                    {"x": .., "y": .., "confidence": ..?} | (x, y) |
                    None`` used when OCR can't find a target.
                    Coordinates may be normalised 0-1000, 0-1
                    fractions, or screenshot pixels (see ``locate``);
                    an explicit ``"normalized": True/False`` or
                    ``"coordinate_space": "normalized_1000"|"fraction"
                    |"pixels"`` in the dict overrides the heuristic.
                    May be async (run to completion if no loop is
                    running in this thread).
    move_duration:  seconds for a full smooth cursor move (visible).
    typing_interval: per-character delay for ``type_text``.
    sleep_fn:       injectable sleep (tests).
    """

    def __init__(self, logger, hub=None, config_store=None,
                 vision_locator: Optional[Callable] = None,
                 move_duration: float = 0.4,
                 typing_interval: float = 0.012,
                 sleep_fn: Callable[[float], None] = time.sleep):
        self.logger = logger
        self.hub = hub
        self.config_store = config_store
        self.vision_locator = vision_locator
        self._sleep = sleep_fn
        self._stop = threading.Event()
        self._dpi_done = False
        self._last_shot_size: Optional[tuple[int, int]] = None
        self._last_monitor_offset: tuple[int, int] = (0, 0)
        cfg = self._desktop_cfg()
        self.move_duration = float(cfg.get("move_duration", move_duration))
        self.typing_interval = float(cfg.get("typing_interval", typing_interval))

    # -- plumbing -----------------------------------------------------------

    def _desktop_cfg(self) -> dict:
        try:
            if self.config_store is not None:
                cfg = self.config_store.get() or {}
                desk = cfg.get("desktop")
                return desk if isinstance(desk, dict) else {}
        except Exception:  # noqa: BLE001 - config must never break control
            pass
        return {}

    def _log(self, message: str, level: str = "info") -> None:
        try:
            method = {"warn": "warning"}.get(level, level)
            getattr(self.logger, method, self.logger.info)("desktop: %s", message)
        except Exception:  # noqa: BLE001
            pass
        if self.hub is not None:
            try:
                self.hub.publish("log", {"level": level, "message": f"🖱 {message}"})
            except Exception:  # noqa: BLE001
                pass

    def _ensure_dpi(self) -> None:
        if not self._dpi_done:
            self._dpi_done = True
            if _enable_dpi_awareness():
                self._log("per-monitor DPI awareness enabled")

    def _pyautogui(self):
        """Import pyautogui fresh (so tests can stub sys.modules) and
        force the corner failsafe ON.  Raises ImportError if absent /
        no display — callers convert that to a failure dict."""
        self._ensure_dpi()
        import pyautogui  # noqa: PLC0415 - lazy: needs a display
        try:
            pyautogui.FAILSAFE = True
        except Exception:  # noqa: BLE001
            pass
        return pyautogui

    @staticmethod
    def _fail(reason: str, **extra: Any) -> dict:
        return {"success": False, "reason": reason, **extra}

    def _guard(self) -> Optional[dict]:
        """Common pre-action check: emergency stop."""
        if self._stop.is_set():
            return self._fail("Desktop control is emergency-stopped, Sir. "
                              "Say 'resume desktop control' to re-enable it.")
        return None

    def _run(self, action: str, fn: Callable[[Any], dict]) -> dict:
        """Run ``fn(pyautogui)`` converting every failure mode —
        stopped, missing dep/display, corner failsafe, OS refusal —
        into a failure dict instead of an exception."""
        stopped = self._guard()
        if stopped:
            self._log(f"{action} refused: emergency stop is on", "warn")
            return stopped
        try:
            gui = self._pyautogui()
        except Exception as exc:  # noqa: BLE001
            reason = (f"I can't control the mouse/keyboard, Sir ({exc}). "
                      "PyAutoGUI may be missing or no display is available.")
            self._log(f"{action} unavailable: {exc}", "error")
            return self._fail(reason)
        try:
            return fn(gui)
        except Exception as exc:  # noqa: BLE001
            failsafe = getattr(gui, "FailSafeException", None)
            if failsafe is not None and isinstance(exc, failsafe):
                reason = ("Desktop action aborted by the corner failsafe, Sir "
                          "(mouse slammed into a screen corner).")
                self._log(f"{action} aborted: corner failsafe", "warn")
                return self._fail(reason, failsafe=True)
            self._log(f"{action} failed: {exc}", "error")
            return self._fail(f"Desktop {action} failed, Sir: {exc}")

    # -- status -------------------------------------------------------------

    def status(self) -> dict:
        """Capability report with human-readable reasons for gaps."""
        reasons: list[str] = []
        gui_ok, screen_size = False, None
        try:
            gui = self._pyautogui()
            gui_ok = True
            size = gui.size()
            screen_size = [int(size[0]), int(size[1])]
        except Exception as exc:  # noqa: BLE001
            reasons.append(f"mouse/keyboard unavailable: {exc} "
                           "(install pyautogui; needs a real display)")
        mss_ok = _spec_ok("mss")
        if not mss_ok:
            reasons.append("mss not installed; screenshots fall back to "
                           "PyAutoGUI/Pillow capture")
        pil_ok = _spec_ok("PIL")
        tess_pkg = _spec_ok("pytesseract")
        tess_bin = shutil.which("tesseract") is not None
        ocr_ok = bool(tess_pkg and tess_bin and pil_ok)
        if not ocr_ok:
            missing = [n for n, ok in (("pytesseract", tess_pkg),
                                       ("tesseract binary", tess_bin),
                                       ("Pillow", pil_ok)) if not ok]
            reasons.append("OCR locate unavailable (missing "
                           + ", ".join(missing)
                           + "); vision fallback "
                           + ("is configured" if self.vision_locator
                              else "is not configured either"))
        return {
            "available": gui_ok,
            "pyautogui": gui_ok,
            "screenshot": bool(mss_ok or (gui_ok and pil_ok)),
            "mss": mss_ok,
            "pillow": pil_ok,
            "ocr": ocr_ok,
            "pytesseract": tess_pkg,
            "tesseract_binary": tess_bin,
            "vision_locator": self.vision_locator is not None,
            "screen_size": screen_size,
            "failsafe": True,
            "stopped": self._stop.is_set(),
            "platform": sys.platform,
            "reasons": reasons,
            "detail": "ready" if gui_ok else "; ".join(reasons),
        }

    def available(self) -> bool:
        """True when mouse/keyboard control can actually run."""
        try:
            self._pyautogui()
            return True
        except Exception:  # noqa: BLE001
            return False

    # -- emergency stop -------------------------------------------------------

    def stop(self) -> dict:
        """Emergency stop: abort any in-flight tween at the next step
        and refuse further actions until ``resume()``."""
        self._stop.set()
        self._log("emergency stop engaged", "warn")
        return {"success": True, "stopped": True}

    def resume(self) -> dict:
        self._stop.clear()
        self._log("desktop control resumed")
        return {"success": True, "stopped": False}

    clear_stop = resume

    @property
    def stopped(self) -> bool:
        return self._stop.is_set()

    # -- screen geometry ------------------------------------------------------

    def screen_size(self) -> Optional[tuple[int, int]]:
        try:
            size = self._pyautogui().size()
            return int(size[0]), int(size[1])
        except Exception:  # noqa: BLE001
            return None

    def position(self) -> Optional[tuple[int, int]]:
        try:
            pos = self._pyautogui().position()
            return int(pos[0]), int(pos[1])
        except Exception:  # noqa: BLE001
            return None

    def _clamp(self, gui, x: float, y: float) -> tuple[int, int]:
        try:
            size = gui.size()
            return clamp_point(x, y, int(size[0]), int(size[1]))
        except Exception:  # noqa: BLE001
            return int(round(x)), int(round(y))

    # -- screenshot -----------------------------------------------------------

    def screenshot(self) -> tuple[bytes, int, int]:
        """Capture the primary monitor.  Returns ``(png, width, height)``
        in screenshot pixels.  Raises RuntimeError with a readable
        reason when capture is impossible (callers like
        ``click_target`` convert it to a failure dict)."""
        self._ensure_dpi()
        errors: list[str] = []
        try:
            import mss  # noqa: PLC0415
            import mss.tools  # noqa: PLC0415
            with mss.mss() as sct:
                monitor = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
                shot = sct.grab(monitor)
                png = mss.tools.to_png(shot.rgb, shot.size)
                width, height = int(shot.size[0]), int(shot.size[1])
                self._last_shot_size = (width, height)
                self._last_monitor_offset = (int(monitor.get("left", 0)),
                                             int(monitor.get("top", 0)))
                self._log(f"screenshot captured ({width}x{height})")
                return png, width, height
        except Exception as exc:  # noqa: BLE001
            errors.append(f"mss: {exc}")
        try:  # fallback: PyAutoGUI + Pillow
            gui = self._pyautogui()
            image = gui.screenshot()
            buf = io.BytesIO()
            image.save(buf, format="PNG")
            width, height = int(image.size[0]), int(image.size[1])
            self._last_shot_size = (width, height)
            self._last_monitor_offset = (0, 0)
            self._log(f"screenshot captured via PyAutoGUI ({width}x{height})")
            return buf.getvalue(), width, height
        except Exception as exc:  # noqa: BLE001
            errors.append(f"pyautogui: {exc}")
        raise RuntimeError("screen capture unavailable (" + "; ".join(errors) + ")")

    def save_screenshot(self, path: str | Path) -> dict:
        try:
            png, width, height = self.screenshot()
            target = Path(path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(png)
        except Exception as exc:  # noqa: BLE001
            self._log(f"save_screenshot failed: {exc}", "error")
            return self._fail(f"I couldn't save a screenshot, Sir: {exc}")
        self._log(f"screenshot saved to {target} ({width}x{height})")
        return {"success": True, "path": str(target),
                "width": width, "height": height, "bytes": len(png)}

    # -- locate: OCR, then vision --------------------------------------------

    def _ocr_data(self, png: bytes) -> Optional[Any]:
        """pytesseract word boxes for a PNG, or None when OCR is
        unavailable (package/binary missing) — never raises."""
        try:
            import pytesseract  # noqa: PLC0415
            from PIL import Image  # noqa: PLC0415
            bundled = find_tesseract()
            if bundled:
                pytesseract.pytesseract.tesseract_cmd = bundled
            output = getattr(pytesseract, "Output", None)
            dict_type = getattr(output, "DICT", "dict")
            return pytesseract.image_to_data(
                Image.open(io.BytesIO(png)), output_type=dict_type)
        except Exception as exc:  # noqa: BLE001
            self._log(f"OCR unavailable: {exc}", "warn")
            return None

    def _shot_to_screen(self, x: float, y: float,
                        shot_size: Optional[tuple[int, int]]) -> tuple[int, int]:
        """Screenshot pixels -> screen points (scale + monitor offset)."""
        shot = shot_size or self._last_shot_size
        screen = self.screen_size()
        if shot and screen:
            sx, sy = scale_point(x, y, shot[0], shot[1], screen[0], screen[1])
            # Monitor offset is in screen points; only meaningful when
            # the shot came from our own capture of that monitor.
            ox, oy = self._last_monitor_offset if shot == self._last_shot_size else (0, 0)
            return sx + ox, sy + oy
        return int(round(x)), int(round(y))

    def locate_text(self, text: str, screenshot_png: Optional[bytes] = None,
                    shot_size: Optional[tuple[int, int]] = None
                    ) -> Optional[tuple[int, int, float]]:
        """OCR-locate ``text`` on screen.  Returns ``(x, y, confidence)``
        in *screen points* (ready to click), or None when OCR is
        unavailable or the text isn't found."""
        png = screenshot_png
        if png is None:
            try:
                png, w, h = self.screenshot()
                shot_size = shot_size or (w, h)
            except RuntimeError as exc:
                self._log(f"locate_text '{text}': {exc}", "warn")
                return None
        if shot_size is None:
            shot_size = _png_size(png) or self._last_shot_size
        data = self._ocr_data(png)
        if data is None:
            return None
        hit = find_text_in_ocr_data(data, text)
        if hit is None:
            self._log(f"OCR did not find '{text}' on screen")
            return None
        x, y = self._shot_to_screen(hit[0], hit[1], shot_size)
        self._log(f"OCR located '{text}' at ({x}, {y}) "
                  f"confidence {hit[2]:.2f}")
        return x, y, hit[2]

    def ocr_text(self) -> str:
        """All OCR words currently on screen (verification / QR check)."""
        try:
            png, w, h = self.screenshot()
        except RuntimeError:
            return ""
        data = self._ocr_data(png)
        if not data:
            return ""
        words = [str(x).strip() for x in (data.get("text") or [])
                 if str(x).strip()]
        return " ".join(words)

    def locate_all_text(self, text: str) -> list[tuple[int, int]]:
        """Every OCR occurrence of ``text`` (multiple-chat detection)."""
        try:
            png, w, h = self.screenshot()
        except RuntimeError:
            return []
        data = self._ocr_data(png)
        if not data:
            return []
        target = _norm_word(text.split()[0]) if text.split() else ""
        hits: list[tuple[int, int]] = []
        rows = _ocr_rows(data)
        for row in rows:
            if target and _norm_word(row.get("text")) == target:
                x, y = self._shot_to_screen(row["left"] + row["width"] / 2, row["top"] + row["height"] / 2, (w, h))
                if all(abs(x - hx) > 40 or abs(y - hy) > 25
                       for hx, hy in hits):
                    hits.append((x, y))
        return hits

    def locate(self, target_description: str,
               screenshot_png: Optional[bytes] = None,
               shot_size: Optional[tuple[int, int]] = None) -> Optional[dict]:
        """Locate a target by description: OCR text first, then the
        vision fallback.  Returns ``{"x", "y", "confidence", "source"}``
        in screen points, or None.

        The vision locator receives ``(description, png_b64)`` and may
        return ``{"x", "y", ...}`` or ``(x, y)``.  Coordinate space:
        explicit ``coordinate_space``/``normalized`` wins; otherwise
        both values <= 1 are 0-1 fractions, both <= 1000 are
        normalised 0-1000 (vision-model convention), and anything
        larger is screenshot pixels."""
        description = str(target_description or "").strip()
        if not description:
            return None
        png = screenshot_png
        if png is None:
            try:
                png, w, h = self.screenshot()
                shot_size = shot_size or (w, h)
            except RuntimeError as exc:
                self._log(f"locate '{description}': {exc}", "warn")
                return None
        if shot_size is None:
            shot_size = _png_size(png) or self._last_shot_size

        hit = self.locate_text(description, png, shot_size)
        if hit is not None:
            return {"x": hit[0], "y": hit[1], "confidence": hit[2],
                    "source": "ocr"}

        if self.vision_locator is None:
            self._log(f"could not locate '{description}' "
                      "(OCR missed, no vision fallback configured)", "warn")
            return None
        try:
            result = self.vision_locator(
                description, base64.b64encode(png).decode("ascii"))
            if inspect.iscoroutine(result):
                try:
                    result = asyncio.run(result)
                except RuntimeError:  # a loop is already running here
                    result.close()
                    self._log("vision locator is async but an event loop "
                              "is running; wrap it synchronously", "error")
                    return None
        except Exception as exc:  # noqa: BLE001
            self._log(f"vision locate '{description}' failed: {exc}", "error")
            return None
        parsed = _parse_vision_result(result, shot_size)
        if parsed is None:
            self._log(f"vision did not locate '{description}'")
            return None
        px, py, conf = parsed
        x, y = self._shot_to_screen(px, py, shot_size)
        self._log(f"vision located '{description}' at ({x}, {y}) "
                  f"confidence {conf:.2f}")
        return {"x": x, "y": y, "confidence": conf, "source": "vision"}

    # -- mouse ----------------------------------------------------------------

    def _tween_to(self, gui, x: int, y: int,
                  duration: Optional[float]) -> bool:
        """Smooth visible move; False if emergency-stopped mid-move.
        Raises whatever pyautogui raises (failsafe etc.)."""
        duration = self.move_duration if duration is None else float(duration)
        try:
            pos = gui.position()
            start = (int(pos[0]), int(pos[1]))
        except Exception:  # noqa: BLE001
            start = (x, y)
        distance = math.hypot(x - start[0], y - start[1])
        if duration <= 0 or distance < 2:
            gui.moveTo(x, y, duration=0)
            return True
        steps = int(min(60, max(8, distance / 18)))
        interval = duration / steps
        for px, py in tween_points(start, (x, y), steps):
            if self._stop.is_set():
                self._log("mouse move aborted: emergency stop", "warn")
                return False
            gui.moveTo(px, py, duration=0)
            if interval > 0:
                self._sleep(interval)
        return True

    def move_to(self, x: float, y: float,
                duration: Optional[float] = None) -> dict:
        def do(gui):
            tx, ty = self._clamp(gui, x, y)
            if not self._tween_to(gui, tx, ty, duration):
                return self._fail("Mouse move aborted by emergency stop, Sir.",
                                  stopped=True)
            self._log(f"mouse moved to ({tx}, {ty})")
            return {"success": True, "action": "move", "x": tx, "y": ty}
        return self._run("move", do)

    def demo_move(self, radius: int = 130) -> dict:
        """Visible proof of control (v2.0.8): smooth circle around the
        current cursor position, then return to exactly where it was."""
        def do(gui):
            pos = gui.position()
            cx, cy = int(pos[0]), int(pos[1])
            size = gui.size()
            # Keep the whole circle on screen (and off the failsafe corners).
            cx = max(radius + 10, min(cx, int(size[0]) - radius - 10))
            cy = max(radius + 10, min(cy, int(size[1]) - radius - 10))
            if not self._tween_to(gui, cx + radius, cy, 0.35):
                return self._fail("Mouse demo aborted by emergency stop, Sir.",
                                  stopped=True)
            steps = 24
            for i in range(1, steps + 1):
                if self._stop.is_set():
                    return self._fail("Mouse demo aborted by emergency stop, Sir.",
                                      stopped=True)
                ang = 2 * math.pi * i / steps
                x, y = self._clamp(gui, cx + radius * math.cos(ang),
                                   cy + radius * math.sin(ang))
                gui.moveTo(x, y, duration=0)
                self._sleep(0.035)
            if not self._tween_to(gui, int(pos[0]), int(pos[1]), 0.35):
                return self._fail("Mouse demo aborted by emergency stop, Sir.",
                                  stopped=True)
            self._log("mouse demo: circle + return to start")
            return {"success": True, "action": "demo_move",
                    "x": int(pos[0]), "y": int(pos[1])}
        return self._run("demo_move", do)

    def click(self, x: Optional[float] = None, y: Optional[float] = None,
              button: str = "left", clicks: int = 1,
              duration: Optional[float] = None) -> dict:
        button = str(button or "left").lower()
        if button not in ("left", "right", "middle"):
            return self._fail(f"Unknown mouse button '{button}', Sir.")
        clicks = max(1, int(clicks))

        def do(gui):
            tx = ty = None
            if x is not None and y is not None:
                tx, ty = self._clamp(gui, x, y)
                if not self._tween_to(gui, tx, ty, duration):
                    return self._fail("Click aborted by emergency stop, Sir.",
                                      stopped=True)
            gui.click(tx, ty, button=button, clicks=clicks)
            where = f" at ({tx}, {ty})" if tx is not None else " at current position"
            self._log(f"{button} click x{clicks}{where}")
            return {"success": True, "action": "click", "x": tx, "y": ty,
                    "button": button, "clicks": clicks}
        return self._run("click", do)

    def double_click(self, x: Optional[float] = None,
                     y: Optional[float] = None) -> dict:
        return self.click(x, y, button="left", clicks=2)

    def right_click(self, x: Optional[float] = None,
                    y: Optional[float] = None) -> dict:
        return self.click(x, y, button="right", clicks=1)

    def drag_to(self, x: float, y: float,
                duration: Optional[float] = None,
                button: str = "left") -> dict:
        """Press at the current position, tween visibly to (x, y),
        release — even if stopped/failsafed mid-drag."""
        def do(gui):
            tx, ty = self._clamp(gui, x, y)
            gui.mouseDown(button=button)
            try:
                completed = self._tween_to(gui, tx, ty,
                                           self.move_duration * 1.5
                                           if duration is None else duration)
            finally:
                gui.mouseUp(button=button)
            if not completed:
                return self._fail("Drag aborted by emergency stop, Sir.",
                                  stopped=True)
            self._log(f"dragged to ({tx}, {ty})")
            return {"success": True, "action": "drag", "x": tx, "y": ty}
        return self._run("drag", do)

    def scroll(self, amount: int, x: Optional[float] = None,
               y: Optional[float] = None) -> dict:
        """Scroll ``amount`` clicks (positive = up) at (x, y) or the
        current cursor position."""
        def do(gui):
            tx = ty = None
            if x is not None and y is not None:
                tx, ty = self._clamp(gui, x, y)
                if not self._tween_to(gui, tx, ty, None):
                    return self._fail("Scroll aborted by emergency stop, Sir.",
                                      stopped=True)
            gui.scroll(int(amount), x=tx, y=ty)
            self._log(f"scrolled {int(amount)} clicks"
                      + (f" at ({tx}, {ty})" if tx is not None else ""))
            return {"success": True, "action": "scroll",
                    "amount": int(amount), "x": tx, "y": ty}
        return self._run("scroll", do)

    # -- keyboard -------------------------------------------------------------

    def type_text(self, text: str, sensitive: bool = False) -> dict:
        """Type ``text`` at the focused control.  Refuses when
        ``sensitive=True`` (password/OTP field values are never typed
        by JARVIS) or when the text is a labelled secret.  The text
        itself is never logged."""
        text = "" if text is None else str(text)
        if sensitive:
            self._log("type_text refused: sensitive value", "warn")
            return self._fail("I won't type passwords or one-time codes, Sir. "
                              "Please enter that yourself.")
        if _SECRET_LABEL_RE.search(text):
            self._log("type_text refused: looks like a labelled secret", "warn")
            return self._fail("That looks like a password or code, Sir, "
                              "so I won't type it. Please enter it yourself.")
        if not text:
            return self._fail("Nothing to type, Sir.")

        def do(gui):
            method = "write"
            if text.isascii():
                gui.write(text, interval=self.typing_interval)
            else:
                # pyautogui.write only handles ASCII keys; paste instead.
                try:
                    import pyperclip  # noqa: PLC0415 - pyautogui dependency
                    pyperclip.copy(text)
                    gui.hotkey("ctrl", "v")
                    method = "paste"
                except Exception:  # noqa: BLE001
                    gui.write(text, interval=self.typing_interval)
            self._log(f"typed {len(text)} characters ({method})")
            return {"success": True, "action": "type",
                    "chars": len(text), "method": method}
        return self._run("type", do)

    def press(self, key: str) -> dict:
        normalized = _normalize_key(key)
        if not normalized:
            return self._fail("No key given, Sir.")

        def do(gui):
            gui.press(normalized)
            self._log(f"pressed key '{normalized}'")
            return {"success": True, "action": "press", "key": normalized}
        return self._run("press", do)

    def hotkey(self, *keys: str) -> dict:
        """``hotkey("ctrl", "c")`` or ``hotkey("ctrl+c")``."""
        flat: list[str] = []
        for key in keys:
            flat.extend(part for part in str(key).split("+") if part.strip())
        normalized = [_normalize_key(k) for k in flat if _normalize_key(k)]
        if not normalized:
            return self._fail("No keys given, Sir.")

        def do(gui):
            gui.hotkey(*normalized)
            self._log(f"hotkey {'+'.join(normalized)}")
            return {"success": True, "action": "hotkey", "keys": normalized}
        return self._run("hotkey", do)

    # -- high level: find it and click it --------------------------------------

    def click_target(self, description: str, button: str = "left",
                     clicks: int = 1, verify: bool = True) -> dict:
        """Screenshot -> locate (OCR, then vision) -> smooth move ->
        click -> screenshot verify.  Returns a step log plus
        before/after screenshot dimensions/byte sizes and a
        ``changed`` flag (False can still mean the click landed, e.g.
        it only focused a field — ``success`` reflects dispatch)."""
        description = str(description or "").strip()
        steps: list[str] = []
        stopped = self._guard()
        if stopped:
            return {**stopped, "steps": steps,
                    "reply": stopped["reason"]}
        try:
            before_png, bw, bh = self.screenshot()
        except RuntimeError as exc:
            self._log(f"click_target '{description}': {exc}", "error")
            reply = f"I couldn't capture the screen, Sir: {exc}"
            return {"success": False, "reason": reply, "reply": reply,
                    "steps": steps}
        steps.append(f"captured screen ({bw}x{bh})")
        before = {"width": bw, "height": bh, "bytes": len(before_png)}

        found = self.locate(description, before_png, (bw, bh))
        if not found:
            steps.append(f"could not locate '{description}' via OCR"
                         + (" or vision" if self.vision_locator else
                            " (no vision fallback configured)"))
            reply = (f"I couldn't find '{description}' on screen, Sir. "
                     "It may not be visible, or OCR/vision couldn't read it.")
            self._log(f"click_target '{description}': not found", "warn")
            return {"success": False, "reason": reply, "reply": reply,
                    "steps": steps, "before": before, "after": None,
                    "changed": False}
        steps.append(f"located '{description}' at ({found['x']}, {found['y']}) "
                     f"via {found['source']} "
                     f"(confidence {found['confidence']:.2f})")

        result = self.click(found["x"], found["y"], button=button,
                            clicks=clicks)
        if not result.get("success"):
            steps.append(f"click failed: {result.get('reason')}")
            return {"success": False, "reason": result.get("reason"),
                    "reply": result.get("reason"), "steps": steps,
                    "x": found["x"], "y": found["y"],
                    "source": found["source"],
                    "confidence": found["confidence"],
                    "before": before, "after": None, "changed": False}
        steps.append(f"moved mouse smoothly and {button}-clicked "
                     f"({found['x']}, {found['y']})")

        after, changed = None, False
        if verify:
            self._sleep(0.35)  # let the UI react before verifying
            try:
                after_png, aw, ah = self.screenshot()
                after = {"width": aw, "height": ah, "bytes": len(after_png)}
                changed = (hashlib.md5(after_png).digest()
                           != hashlib.md5(before_png).digest())
                steps.append("screen changed after click" if changed
                             else "no visible screen change after click")
            except RuntimeError as exc:
                steps.append(f"verify screenshot failed: {exc}")
        reply = (f"Clicked '{description}', Sir"
                 + ("." if changed or not verify
                    else ", though the screen looks unchanged."))
        self._log(f"click_target '{description}' done "
                  f"(changed={changed})")
        return {"success": True, "reply": reply, "steps": steps,
                "x": found["x"], "y": found["y"],
                "source": found["source"],
                "confidence": found["confidence"],
                "before": before, "after": after, "changed": changed}


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------

def find_tesseract() -> str | None:
    """Bundled Tesseract binary (installer ships it, v2.1.0) or system
    install. Returns path or None (OCR then degrades to vision)."""
    import os
    import shutil
    import sys
    candidates = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates += [os.path.join(meipass, "tesseract", "tesseract.exe"),
                       os.path.join(meipass, "tesseract.exe")]
    exe_dir = os.path.dirname(os.path.abspath(sys.executable))
    candidates += [os.path.join(exe_dir, "tesseract", "tesseract.exe"),
                   os.path.join(exe_dir, "_internal", "tesseract",
                                "tesseract.exe"),
                   r"C:\Program Files\Tesseract-OCR\tesseract.exe"]
    for cand in candidates:
        if os.path.exists(cand):
            return cand
    return shutil.which("tesseract")


def _spec_ok(name: str) -> bool:
    try:
        import importlib.util
        return importlib.util.find_spec(name) is not None
    except Exception:  # noqa: BLE001
        return False


def _png_size(png: bytes) -> Optional[tuple[int, int]]:
    """(width, height) from a PNG header, or via Pillow; else None."""
    try:
        if png[:8] == b"\x89PNG\r\n\x1a\n" and len(png) >= 24:
            return (int.from_bytes(png[16:20], "big"),
                    int.from_bytes(png[20:24], "big"))
    except Exception:  # noqa: BLE001
        pass
    try:
        from PIL import Image  # noqa: PLC0415
        with Image.open(io.BytesIO(png)) as image:
            return int(image.size[0]), int(image.size[1])
    except Exception:  # noqa: BLE001
        return None


def _parse_vision_result(result: Any,
                         shot_size: Optional[tuple[int, int]]
                         ) -> Optional[tuple[int, int, float]]:
    """Vision locator result -> (shot_px, shot_py, confidence)."""
    if result is None:
        return None
    conf = 0.7
    space = None
    if isinstance(result, dict):
        if result.get("success") is False:
            return None
        x, y = result.get("x"), result.get("y")
        if x is None or y is None:  # tolerate {"center": [x, y]}
            center = result.get("center") or result.get("point")
            if isinstance(center, Sequence) and len(center) >= 2:
                x, y = center[0], center[1]
        try:
            conf = float(result.get("confidence", conf))
        except (TypeError, ValueError):
            pass
        space = result.get("coordinate_space") or result.get("space")
        if space is None and "normalized" in result:
            space = "normalized_1000" if result["normalized"] else "pixels"
    elif isinstance(result, Sequence) and len(result) >= 2:
        x, y = result[0], result[1]
        if len(result) >= 3:
            try:
                conf = float(result[2])
            except (TypeError, ValueError):
                pass
    else:
        return None
    try:
        fx, fy = float(x), float(y)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    width, height = shot_size or (0, 0)
    space = str(space).lower() if space else None
    if space in ("fraction", "normalized_1", "0-1", "unit"):
        px, py = normalized_to_pixels(fx, fy, width, height, scale=1.0)
    elif space in ("normalized_1000", "normalized", "0-1000", "1000"):
        px, py = normalized_to_pixels(fx, fy, width, height, scale=1000.0)
    elif space in ("pixels", "pixel", "px", "absolute"):
        px, py = int(round(fx)), int(round(fy))
    elif abs(fx) <= 1.0 and abs(fy) <= 1.0 and (fx or fy):
        px, py = normalized_to_pixels(fx, fy, width, height, scale=1.0)
    elif abs(fx) <= 1000 and abs(fy) <= 1000:
        # Vision-model convention.  A locator returning raw pixels in
        # the top-left 1000x1000 must say so via coordinate_space.
        px, py = normalized_to_pixels(fx, fy, width, height, scale=1000.0)
    else:
        px, py = int(round(fx)), int(round(fy))
    return px, py, min(max(conf, 0.0), 1.0)
