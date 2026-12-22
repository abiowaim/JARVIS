"""Desktop control tests: pure coordinate/OCR helpers + action dispatch
against a stubbed pyautogui/mss/pytesseract.  Must pass headless on
Linux — no display, no real mouse, no tesseract binary."""
import logging
import struct
import sys
import types
import zlib

import pytest

from jarvis.desktop import (
    DesktopController,
    clamp_point,
    find_text_in_ocr_data,
    normalized_to_pixels,
    scale_point,
    tween_points,
)


# --------------------------------------------------------------------------
# Stubs
# --------------------------------------------------------------------------

class FakeFailSafe(Exception):
    pass


class FakePyAutoGUI(types.ModuleType):
    def __init__(self, size=(1920, 1080), pos=(100, 100)):
        super().__init__("pyautogui")
        self.FAILSAFE = False
        self.FailSafeException = FakeFailSafe
        self._size, self._pos = size, pos
        self.calls = []
        self.fail_on = None          # method name that raises failsafe
        self.on_move = None          # hook(x, y) after each moveTo

    def _record(self, name, *args, **kwargs):
        self.calls.append((name, args, kwargs))
        if self.fail_on == name:
            raise FakeFailSafe("corner")

    def size(self):
        return self._size

    def position(self):
        return self._pos

    def moveTo(self, x, y, duration=0):
        self._record("moveTo", x, y, duration=duration)
        self._pos = (x, y)
        if self.on_move:
            self.on_move(x, y)

    def click(self, x=None, y=None, button="left", clicks=1):
        self._record("click", x, y, button=button, clicks=clicks)

    def scroll(self, amount, x=None, y=None):
        self._record("scroll", amount, x=x, y=y)

    def write(self, text, interval=0):
        self._record("write", text, interval=interval)

    def press(self, key):
        self._record("press", key)

    def hotkey(self, *keys):
        self._record("hotkey", *keys)

    def mouseDown(self, button="left"):
        self._record("mouseDown", button=button)

    def mouseUp(self, button="left"):
        self._record("mouseUp", button=button)

    def names(self):
        return [c[0] for c in self.calls]

    def last(self, name):
        return [c for c in self.calls if c[0] == name][-1]


def make_png(width, height, rgb=(0, 0, 0)):
    """Minimal valid PNG (so _png_size / PIL header parsing works)."""
    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw = b"".join(b"\x00" + bytes(rgb) * width for _ in range(height))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


class FakeMSS(types.ModuleType):
    """mss stub: two captures can differ via `frames` queue of rgb."""
    def __init__(self, size=(1920, 1080), frames=None):
        super().__init__("mss")
        self._size = size
        self.frames = list(frames or [])
        self.tools = types.SimpleNamespace(to_png=self._to_png)
        outer = self

        class _SCT:
            monitors = [{"left": 0, "top": 0, "width": size[0], "height": size[1]},
                        {"left": 0, "top": 0, "width": size[0], "height": size[1]}]

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def grab(self, monitor):
                rgb = outer.frames.pop(0) if outer.frames else (10, 20, 30)
                return types.SimpleNamespace(rgb=rgb, size=outer._size)

        self.mss = _SCT

    def _to_png(self, rgb, size):
        return make_png(size[0], size[1], rgb if isinstance(rgb, tuple) else (0, 0, 0))


class FakeHub:
    def __init__(self):
        self.events = []

    def publish(self, event_type, data=None):
        self.events.append((event_type, data))


OCR_DATA = {
    "text": ["File", "Sign", "in", "Settings", "Sign"],
    "left": [10, 500, 560, 800, 1500],
    "top": [10, 400, 400, 400, 900],
    "width": [40, 50, 30, 90, 50],
    "height": [20, 24, 24, 24, 24],
    "conf": ["96", "92", "88", "70", "40"],
    "block_num": [1, 1, 1, 1, 2],
    "par_num": [1, 1, 1, 1, 1],
    "line_num": [1, 2, 2, 2, 1],
}


def fake_pytesseract(data=OCR_DATA):
    mod = types.ModuleType("pytesseract")
    mod.Output = types.SimpleNamespace(DICT="dict")
    mod.image_to_data = lambda image, output_type=None: data
    return mod


def fake_pil():
    pil = types.ModuleType("PIL")
    image_mod = types.ModuleType("PIL.Image")
    image_mod.open = lambda fp: types.SimpleNamespace(size=(1920, 1080))
    pil.Image = image_mod
    return pil, image_mod


@pytest.fixture()
def gui(monkeypatch):
    fake = FakePyAutoGUI()
    monkeypatch.setitem(sys.modules, "pyautogui", fake)
    return fake


@pytest.fixture()
def controller(gui, monkeypatch):
    monkeypatch.setitem(sys.modules, "mss", FakeMSS())
    monkeypatch.setitem(sys.modules, "mss.tools", sys.modules["mss"].tools)
    monkeypatch.setitem(sys.modules, "pytesseract", fake_pytesseract())
    pil, image_mod = fake_pil()
    monkeypatch.setitem(sys.modules, "PIL", pil)
    monkeypatch.setitem(sys.modules, "PIL.Image", image_mod)
    hub = FakeHub()
    ctl = DesktopController(logging.getLogger("test-desktop"), hub=hub,
                            sleep_fn=lambda s: None)
    ctl.hub_events = hub.events
    return ctl


# --------------------------------------------------------------------------
# Pure helpers
# --------------------------------------------------------------------------

def test_scale_point_identity_and_dpi():
    assert scale_point(960, 540, 1920, 1080, 1920, 1080) == (960, 540)
    # 150% scaling: 2880x1620 capture of a 1920x1080 logical desktop.
    assert scale_point(1440, 810, 2880, 1620, 1920, 1080) == (960, 540)
    assert scale_point(10, 10, 0, 0, 1920, 1080) == (10, 10)


def test_normalized_to_pixels():
    assert normalized_to_pixels(500, 500, 1920, 1080) == (960, 540)
    assert normalized_to_pixels(0, 0, 1920, 1080) == (0, 0)
    assert normalized_to_pixels(1000, 1000, 1920, 1080) == (1919, 1079)
    assert normalized_to_pixels(0.5, 0.25, 1920, 1080, scale=1.0) == (960, 270)
    assert normalized_to_pixels(5000, -5, 1920, 1080) == (1919, 0)


def test_clamp_point_avoids_failsafe_corners():
    assert clamp_point(0, 0, 1920, 1080) == (2, 2)
    assert clamp_point(5000, 5000, 1920, 1080) == (1917, 1077)
    assert clamp_point(960, 540, 1920, 1080) == (960, 540)


def test_tween_points_easing_endpoints_and_monotonic():
    pts = tween_points((0, 0), (100, 50), 10)
    assert len(pts) == 10
    assert pts[-1] == (100, 50)
    xs = [p[0] for p in pts]
    assert xs == sorted(xs)
    # Ease-in: first step covers less than a linear step.
    assert pts[0][0] < 10
    assert tween_points((5, 5), (5, 5), 4)[-1] == (5, 5)


# --------------------------------------------------------------------------
# OCR locate (pure)
# --------------------------------------------------------------------------

def test_find_text_phrase_across_boxes():
    hit = find_text_in_ocr_data(OCR_DATA, "sign in")
    # Union of Sign(500..550) + in(560..590), y 400..424.
    assert hit == (545, 412, 0.9)


def test_find_text_single_word_best_confidence():
    hit = find_text_in_ocr_data(OCR_DATA, "Sign")
    assert hit[0] == 525 and hit[2] == 0.92  # not the 0.40 duplicate


def test_find_text_substring_and_miss():
    assert find_text_in_ocr_data(OCR_DATA, "setting") is not None
    assert find_text_in_ocr_data(OCR_DATA, "nonexistent") is None
    assert find_text_in_ocr_data({}, "x") is None
    assert find_text_in_ocr_data(OCR_DATA, "") is None


def test_find_text_list_of_rows():
    rows = [{"text": "OK", "left": 100, "top": 50, "width": 20,
             "height": 10, "conf": 99}]
    assert find_text_in_ocr_data(rows, "ok") == (110, 55, 0.99)


# --------------------------------------------------------------------------
# Status / screenshot
# --------------------------------------------------------------------------

def test_status_and_available(controller, gui):
    assert controller.available() is True
    assert gui.FAILSAFE is True  # forced on
    status = controller.status()
    assert status["available"] is True
    assert status["pyautogui"] is True
    assert status["screen_size"] == [1920, 1080]
    assert status["failsafe"] is True
    assert status["stopped"] is False
    assert isinstance(status["reasons"], list)


def test_screenshot_and_save(controller, tmp_path):
    png, w, h = controller.screenshot()
    assert (w, h) == (1920, 1080)
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    out = tmp_path / "shot.png"
    result = controller.save_screenshot(out)
    assert result["success"] is True
    assert out.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"


def test_unavailable_without_pyautogui(monkeypatch):
    monkeypatch.setitem(sys.modules, "pyautogui", None)  # import raises
    ctl = DesktopController(logging.getLogger("t"), sleep_fn=lambda s: None)
    assert ctl.available() is False
    result = ctl.click(10, 10)
    assert result["success"] is False and result["reason"]
    assert ctl.status()["available"] is False
    assert ctl.status()["reasons"]


# --------------------------------------------------------------------------
# Mouse / keyboard dispatch
# --------------------------------------------------------------------------

def test_move_click_double_right_scroll(controller, gui):
    assert controller.move_to(960, 540)["success"]
    moves = [c for c in gui.calls if c[0] == "moveTo"]
    assert len(moves) > 3                      # smooth tween, not teleport
    assert moves[-1][1][:2] == (960, 540)

    gui.calls.clear()
    result = controller.click(500, 400)
    assert result["success"] and result["x"] == 500
    assert gui.last("click")[1][:2] == (500, 400)
    assert gui.last("click")[2] == {"button": "left", "clicks": 1}

    controller.double_click(500, 400)
    assert gui.last("click")[2]["clicks"] == 2
    controller.right_click(500, 400)
    assert gui.last("click")[2]["button"] == "right"

    controller.scroll(-5, 600, 300)
    name, args, kwargs = gui.last("scroll")
    assert args[0] == -5 and kwargs == {"x": 600, "y": 300}

    controller.click()  # at current position
    assert gui.last("click")[1][:2] == (None, None)


def test_click_clamps_to_screen(controller, gui):
    result = controller.click(99999, -50)
    assert (result["x"], result["y"]) == (1917, 2)


def test_drag_presses_tweens_releases(controller, gui):
    gui.calls.clear()
    assert controller.drag_to(800, 600)["success"]
    names = gui.names()
    assert names[0] == "mouseDown" and names[-1] == "mouseUp"
    assert names.count("moveTo") > 3


def test_type_press_hotkey(controller, gui):
    assert controller.type_text("hello world")["success"]
    assert gui.last("write")[1][0] == "hello world"
    controller.press("return")
    assert gui.last("press")[1][0] == "enter"
    controller.press("esc")
    assert gui.last("press")[1][0] == "escape"
    controller.hotkey("ctrl", "c")
    assert gui.last("hotkey")[1] == ("ctrl", "c")
    controller.hotkey("ctrl+shift+t")
    assert gui.last("hotkey")[1] == ("ctrl", "shift", "t")


def test_actions_are_logged_to_hub(controller):
    controller.click(500, 400)
    logs = [d for t, d in controller.hub_events if t == "log"]
    assert any("click" in d["message"] for d in logs)


# --------------------------------------------------------------------------
# Safety: sensitive typing, stop, failsafe
# --------------------------------------------------------------------------

def test_type_text_refuses_sensitive(controller, gui):
    gui.calls.clear()
    assert controller.type_text("hunter2", sensitive=True)["success"] is False
    assert controller.type_text("password: hunter2")["success"] is False
    assert controller.type_text("otp=123456")["success"] is False
    assert "write" not in gui.names()
    # Ordinary prose mentioning passwords is fine.
    assert controller.type_text("the password field is empty")["success"]


def test_typed_text_never_logged(controller):
    controller.type_text("my secret diary entry")
    messages = " ".join(d["message"] for _, d in controller.hub_events)
    assert "secret diary" not in messages


def test_emergency_stop_blocks_and_resume(controller, gui):
    controller.stop()
    assert controller.stopped is True
    gui.calls.clear()
    assert controller.move_to(500, 500)["success"] is False
    assert controller.click(500, 500)["success"] is False
    assert controller.type_text("hi")["success"] is False
    assert gui.calls == []
    controller.resume()
    assert controller.move_to(500, 500)["success"] is True


def test_stop_aborts_tween_mid_move(controller, gui):
    gui.on_move = lambda x, y: controller.stop()
    result = controller.move_to(1500, 900)
    assert result["success"] is False
    assert result.get("stopped") is True
    moves = [c for c in gui.calls if c[0] == "moveTo"]
    assert len(moves) == 1  # aborted at the next step


def test_corner_failsafe_is_caught(controller, gui):
    gui.fail_on = "click"
    result = controller.click(500, 400)
    assert result["success"] is False
    assert result.get("failsafe") is True


# --------------------------------------------------------------------------
# Locate: OCR first, vision fallback, coordinate spaces
# --------------------------------------------------------------------------

def test_locate_text_ocr(controller):
    hit = controller.locate_text("Settings", make_png(1920, 1080),
                                 (1920, 1080))
    assert hit == (845, 412, 0.7)


def test_locate_ocr_first(controller):
    found = controller.locate("Settings", make_png(1920, 1080), (1920, 1080))
    assert found["source"] == "ocr"
    assert (found["x"], found["y"]) == (845, 412)


def test_locate_vision_normalized_1000(controller):
    seen = {}

    def vision(description, png_b64):
        seen["description"], seen["b64"] = description, png_b64
        return {"x": 500, "y": 500, "confidence": 0.8}

    controller.vision_locator = vision
    found = controller.locate("the blue submit button",
                              make_png(1920, 1080), (1920, 1080))
    assert found == {"x": 960, "y": 540, "confidence": 0.8, "source": "vision"}
    assert seen["description"] == "the blue submit button"
    assert seen["b64"]  # base64 screenshot handed over


def test_locate_vision_pixels_and_fraction(controller):
    controller.vision_locator = lambda d, b: {"x": 1500, "y": 800}
    found = controller.locate("icon", make_png(1920, 1080), (1920, 1080))
    assert (found["x"], found["y"]) == (1500, 800)

    controller.vision_locator = lambda d, b: {"x": 0.25, "y": 0.5}
    found = controller.locate("icon", make_png(1920, 1080), (1920, 1080))
    assert (found["x"], found["y"]) == (480, 540)

    # Explicit pixels in the top-left 1000x1000 must be honoured.
    controller.vision_locator = lambda d, b: {
        "x": 300, "y": 200, "coordinate_space": "pixels"}
    found = controller.locate("icon", make_png(1920, 1080), (1920, 1080))
    assert (found["x"], found["y"]) == (300, 200)


def test_locate_scales_shot_pixels_to_screen(controller, gui):
    # Screenshot is 2x the logical screen (DPI): OCR hit at shot
    # (845, 412) on a 3840x2160 capture -> screen (422/423, 206).
    hit = controller.locate_text("Settings", make_png(3840, 2160),
                                 (3840, 2160))
    assert hit[0] in (422, 423) and hit[1] == 206


def test_locate_not_found(controller):
    assert controller.locate("no such thing", make_png(1920, 1080),
                             (1920, 1080)) is None
    controller.vision_locator = lambda d, b: None
    assert controller.locate("no such thing", make_png(1920, 1080),
                             (1920, 1080)) is None


# --------------------------------------------------------------------------
# click_target end to end (stubbed)
# --------------------------------------------------------------------------

def test_click_target_success_and_changed(controller, gui, monkeypatch):
    fake_mss = FakeMSS(frames=[(10, 20, 30), (200, 0, 0)])  # before != after
    monkeypatch.setitem(sys.modules, "mss", fake_mss)
    monkeypatch.setitem(sys.modules, "mss.tools", fake_mss.tools)
    result = controller.click_target("Settings")
    assert result["success"] is True
    assert (result["x"], result["y"]) == (845, 412)
    assert result["source"] == "ocr"
    assert result["changed"] is True
    assert result["before"]["width"] == 1920
    assert result["after"]["width"] == 1920
    assert result["steps"] and "Settings" in result["reply"]
    assert gui.last("click")[1][:2] == (845, 412)


def test_click_target_not_found(controller, gui):
    gui.calls.clear()
    result = controller.click_target("the invisible button")
    assert result["success"] is False
    assert result["changed"] is False
    assert "click" not in gui.names()
    assert result["steps"]


def test_click_target_vision_fallback(controller, gui):
    controller.vision_locator = lambda d, b: {"x": 250, "y": 750,
                                              "confidence": 0.6}
    result = controller.click_target("the trash icon")
    assert result["success"] is True
    assert result["source"] == "vision"
    assert (result["x"], result["y"]) == (480, 810)
