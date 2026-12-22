"""Vision: pure-function gesture classification + optional camera loop.

Landmarks are the 21 MediaPipe Hands points, each (x, y) or (x, y, z)
in normalised image coordinates (y grows downward), or dicts with x/y/z.
The classifier needs no camera, OpenCV or MediaPipe, so it is unit-testable.
"""
from __future__ import annotations

import importlib.util
import math
import threading
import time
from typing import Sequence

Point = Sequence[float] | dict

FINGERS = {  # name -> (tip, pip, mcp)
    "index": (8, 6, 5), "middle": (12, 10, 9), "ring": (16, 14, 13), "pinky": (20, 18, 17),
}
THUMB_TIP, THUMB_IP, THUMB_MCP = 4, 3, 2
WRIST = 0


def _xy(p: Point) -> tuple[float, float]:
    if isinstance(p, dict):
        return float(p["x"]), float(p["y"])
    return float(p[0]), float(p[1])


def _dist(a: Point, b: Point) -> float:
    ax, ay = _xy(a); bx, by = _xy(b)
    return math.hypot(ax - bx, ay - by)


def finger_extended(landmarks: Sequence[Point], finger: str) -> bool:
    tip, pip, _mcp = FINGERS[finger]
    # Extended when the tip is meaningfully farther from the wrist than the PIP joint.
    return _dist(landmarks[tip], landmarks[WRIST]) > _dist(landmarks[pip], landmarks[WRIST]) * 1.12


def thumb_extended(landmarks: Sequence[Point]) -> bool:
    return _dist(landmarks[THUMB_TIP], landmarks[WRIST]) > _dist(landmarks[THUMB_IP], landmarks[WRIST]) * 1.08


def classify_gesture(landmarks: Sequence[Point]) -> dict:
    """Classify one hand's 21 landmarks into a named gesture."""
    if not landmarks or len(landmarks) < 21:
        return {"gesture": "none", "confidence": 0.0, "fingers": {}}
    fingers = {name: finger_extended(landmarks, name) for name in FINGERS}
    thumb = thumb_extended(landmarks)
    extended = [n for n, v in fingers.items() if v]
    pinch_dist = _dist(landmarks[THUMB_TIP], landmarks[FINGERS["index"][0]])

    if pinch_dist < 0.045:
        gesture, conf = "pinch", 0.95
    elif len(extended) == 4 and thumb:
        gesture, conf = "open_palm", 0.95
    elif len(extended) == 4:
        gesture, conf = "four_fingers", 0.85
    elif set(extended) == {"index", "middle"}:
        gesture, conf = "victory", 0.92
    elif extended == ["index"]:
        gesture, conf = "point", 0.9
    elif not extended and thumb and _xy(landmarks[THUMB_TIP])[1] < _xy(landmarks[THUMB_MCP])[1] - 0.03:
        gesture, conf = "thumbs_up", 0.92
    elif not extended and thumb and _xy(landmarks[THUMB_TIP])[1] > _xy(landmarks[THUMB_MCP])[1] + 0.03:
        gesture, conf = "thumbs_down", 0.88
    elif not extended and not thumb:
        gesture, conf = "fist", 0.93
    else:
        gesture, conf = "unknown", 0.4
    return {"gesture": gesture, "confidence": conf, "fingers": {**fingers, "thumb": thumb},
            "pinch_distance": round(pinch_dist, 4)}


class SwipeDetector:
    """Detect horizontal swipes from a stream of palm-centre x positions."""

    def __init__(self, threshold: float = 0.28, window_seconds: float = 0.8):
        self.threshold = threshold
        self.window = window_seconds
        self._samples: list[tuple[float, float]] = []  # (ts, x)

    def update(self, x: float, ts: float | None = None) -> str | None:
        ts = time.monotonic() if ts is None else ts
        self._samples.append((ts, x))
        self._samples = [(t, v) for t, v in self._samples if ts - t <= self.window]
        if len(self._samples) < 2:
            return None
        delta = x - self._samples[0][1]
        if delta >= self.threshold:
            self._samples.clear(); return "swipe_right"
        if delta <= -self.threshold:
            self._samples.clear(); return "swipe_left"
        return None


class TwoHandZoom:
    """Detect pinch-zoom from the distance between two palm centres."""

    def __init__(self, ratio_threshold: float = 1.35):
        self.ratio_threshold = ratio_threshold
        self._baseline: float | None = None

    def update(self, hand_a: Sequence[Point], hand_b: Sequence[Point]) -> dict:
        dist = _dist(hand_a[WRIST], hand_b[WRIST])
        if self._baseline is None or self._baseline <= 0:
            self._baseline = dist
            return {"gesture": "zoom_baseline", "distance": round(dist, 4), "ratio": 1.0}
        ratio = dist / self._baseline
        gesture = "zoom_in" if ratio >= self.ratio_threshold else (
            "zoom_out" if ratio <= 1 / self.ratio_threshold else "zoom_hold")
        if gesture != "zoom_hold":
            self._baseline = dist
        return {"gesture": gesture, "distance": round(dist, 4), "ratio": round(ratio, 3)}

    def reset(self) -> None:
        self._baseline = None


def vision_status() -> dict:
    cv2 = importlib.util.find_spec("cv2") is not None
    mp = importlib.util.find_spec("mediapipe") is not None
    return {
        "available": bool(cv2 and mp),
        "opencv": cv2, "mediapipe": mp,
        "detail": "ready" if (cv2 and mp) else "Install optional deps: opencv-python and mediapipe (requirements-optional.txt).",
    }


class VisionService:
    """Optional camera loop; emits gesture events through the hub when running."""

    def __init__(self, hub, logger):
        self.hub = hub
        self.logger = logger
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self.running = False
        self.last_gesture: dict | None = None

    def start(self, device_index: int = 0) -> dict:
        status = vision_status()
        if not status["available"]:
            return {"success": False, "reason": status["detail"], **status}
        if self.running:
            return {"success": True, "running": True, "detail": "already running"}
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, args=(device_index,), daemon=True, name="jarvis-vision")
        self._thread.start()
        self.running = True
        return {"success": True, "running": True}

    def stop(self) -> dict:
        self._stop.set()
        self.running = False
        return {"success": True, "running": False}

    def _loop(self, device_index: int) -> None:  # pragma: no cover - needs camera + optional deps
        try:
            import cv2  # type: ignore
            import mediapipe as mp  # type: ignore
        except Exception as exc:  # noqa: BLE001
            self.hub.publish("gesture", {"gesture": "error", "detail": str(exc)})
            self.running = False
            return
        cap = cv2.VideoCapture(device_index)
        swipe = SwipeDetector()
        zoom = TwoHandZoom()
        last_emit = 0.0
        try:
            with mp.solutions.hands.Hands(max_num_hands=2, min_detection_confidence=0.6) as hands:
                while not self._stop.is_set():
                    ok, frame = cap.read()
                    if not ok:
                        break
                    result = hands.process(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
                    now = time.monotonic()
                    if result.multi_hand_landmarks and now - last_emit > 0.15:
                        hands_lm = [[(p.x, p.y, p.z) for p in h.landmark] for h in result.multi_hand_landmarks]
                        event = classify_gesture(hands_lm[0])
                        palm_x = hands_lm[0][WRIST][0]
                        swiped = swipe.update(palm_x)
                        if swiped:
                            event = {"gesture": swiped, "confidence": 0.9}
                        elif len(hands_lm) == 2:
                            z = zoom.update(hands_lm[0], hands_lm[1])
                            if z["gesture"] in ("zoom_in", "zoom_out"):
                                event = {**z, "confidence": 0.85}
                        self.last_gesture = event
                        self.hub.publish("gesture", event)
                        last_emit = now
        except Exception as exc:  # noqa: BLE001
            self.logger.exception("vision loop failed")
            self.hub.publish("gesture", {"gesture": "error", "detail": str(exc)})
        finally:
            cap.release()
            self.running = False
