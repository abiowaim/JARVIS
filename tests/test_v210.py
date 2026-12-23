"""v2.1.0: Urdu/Roman Urdu routing, concise anti-yapper, Execution Mode
cursor recipes (WhatsApp confirm gate), mini mode config, version."""
import asyncio
import json
import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from jarvis.app import create_app
from jarvis.commands import CommandRouter
from jarvis.execution import ExecutionEngine
from jarvis.i18n import (concise_reply, normalize_urdu_command,
                         reply_language, t)
from jarvis.state import ConfigStore, Database, EventHub, build_system_prompt
from jarvis.voice import STT_MODELS, VoiceService, resolve_stt_model


# ---- Urdu normalisation ---------------------------------------------------
@pytest.mark.parametrize("raw,expected", [
    ("chrome kholo", "open chrome"),
    ("youtube kholo", "open youtube"),
    ("chrome band karo", "close chrome"),
    ("mouse ghumao", "move my mouse"),
    ("scroll karo", "scroll down"),
    ("upar scroll karo", "scroll up"),
    ("whatsapp parho", "read my whatsapp"),
    ("email parho", "read my emails"),
    ("yeh kya hai screen par", "what's on my screen"),
    ("screenshot lo", "take screenshot"),
    ("clipboard parho", "read clipboard"),
    ("awaz barhao", "volume up"),
    ("window choti karo", "minimize window"),
    ("window left lagao", "snap window left"),
    ("urdu mein baat karo", "set language mix"),
    ("execution mode on", "execution mode on"),
    ("zyada mat bolo", "set reply length concise"),
    ("ruk jao", "stop task"),
    ("shukriya", "thanks"),
    ("واٹس ایپ پڑھو", "read my whatsapp"),
    ("ماؤس گھماؤ", "move my mouse"),
])
def test_urdu_routing(raw, expected):
    assert normalize_urdu_command(raw) == expected


def test_urdu_whatsapp_body_preserved():
    out = normalize_urdu_command(
        "Ahmed ko WhatsApp par message likho ke class kal 10 baje hai")
    assert out == ("message Ahmed on whatsapp saying "
                   "class kal 10 baje hai")


def test_urdu_browser_search_first_result():
    out = normalize_urdu_command(
        "Chrome mein Hajvery College search karo aur pehla result kholo")
    assert out == "browser search Hajvery College and open first result"


def test_urdu_youtube_and_notepad_and_alarm():
    assert normalize_urdu_command("youtube par lofi music chalao") == \
        "play lofi music on youtube"
    assert normalize_urdu_command("notepad mein likho hello students") == \
        "type in notepad: hello students"
    assert normalize_urdu_command("kal subah 7 baje alarm lagao") == \
        "set alarm tomorrow for 7am"
    assert normalize_urdu_command("meeting lagao kal") is not None


def test_english_untouched():
    assert normalize_urdu_command("open chrome") is None
    assert normalize_urdu_command("what is photosynthesis") is None


# ---- concise / language -----------------------------------------------------
def test_concise_cap():
    cfg = {"general": {"language": "mix", "reply_length": "concise"}}
    long = "One. Two. Three. Four. Five."
    assert concise_reply(long, cfg) == "One. Two."
    assert concise_reply(long, cfg, detail=True) == long
    cfg["general"]["reply_length"] = "detailed"
    assert concise_reply(long, cfg) == long


def test_language_strings_and_prompt():
    mix = {"general": {"language": "mix"}}
    ur = {"general": {"language": "ur"}}
    assert t(mix, "done", "Sir") == "Ho gaya, Sir."
    assert "ہو گیا" in t(ur, "done", "Sir")
    assert reply_language({}) == "mix"
    prompt = build_system_prompt(mix)
    assert "Roman Urdu" in prompt and "CONCISE" in prompt
    assert "mouse" in prompt  # capabilities never dropped


def test_stt_multilingual_for_urdu():
    assert resolve_stt_model({"general": {"language": "mix"},
                              "voice": {"stt_model": "base.en"}}) == "small"
    assert resolve_stt_model({"general": {"language": "en"},
                              "voice": {"stt_model": "base.en"}}) == "base.en"
    assert "small" in STT_MODELS and "base" in STT_MODELS


def test_piper_urdu_voices_registered(tmp_path):
    store = ConfigStore(tmp_path)
    voice = VoiceService(store, logging.getLogger("t"))
    assert "ur_PK-fasih-medium" in voice.PIPER_VOICES
    assert "ur_PK-aegis_female-medium" in voice.PIPER_VOICES
    status = voice.piper_status()
    assert status["urdu_voice"] == "ur_PK-fasih-medium"
    assert status["urdu_downloaded"] is False


def test_config_migration_defaults(tmp_path):
    (tmp_path / "config.json").write_text(json.dumps(
        {"general": {"autostart": True}, "setup_complete": True}))
    store = ConfigStore(tmp_path)
    g = store.get()["general"]
    assert g["language"] == "mix"
    assert g["reply_length"] == "concise"
    assert g["execution_mode"] is True
    assert g["mini_mode"] is True


# ---- Execution recipes with mocked desktop ----------------------------------
class FakeDesktop:
    def __init__(self, fail_targets=(), ocr="Ahmed class kal 10 baje hai"):
        self.calls = []
        self.fail = set(fail_targets)
        self._ocr = ocr

    def stopped(self):
        return False

    def click_target(self, target, **kw):
        self.calls.append(("click_target", target))
        if target in self.fail:
            return {"success": False, "reason": f"not found {target}"}
        return {"success": True}

    def click(self, x, y, **kw):
        self.calls.append(("click", x, y))
        return {"success": True}

    def type_text(self, text):
        self.calls.append(("type", text))
        return {"success": True}

    def press(self, key):
        self.calls.append(("press", key))
        return {"success": True}

    def hotkey(self, *keys):
        self.calls.append(("hotkey", keys))
        return {"success": True}

    def scroll(self, amount):
        self.calls.append(("scroll", amount))
        return {"success": True}

    def move_to(self, x, y):
        self.calls.append(("move", x, y))
        return {"success": True}

    def screen_size(self):
        return (1920, 1080)

    def ocr_text(self):
        return self._ocr

    def locate_all_text(self, name):
        return [(100, 200)]

    def save_screenshot(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_bytes(b"png")
        return {"success": True, "path": str(path)}


def _engine(tmp_path, desktop):
    store = ConfigStore(tmp_path)
    store.update({"privacy": {"full_control": True,
                              "desktop_automation": True}})
    return ExecutionEngine(desktop, EventHub(), logging.getLogger("t"),
                           store, sleep=lambda s: None), store


def test_whatsapp_cursor_draft_stops_before_send(tmp_path, monkeypatch):
    desktop = FakeDesktop()
    engine, _ = _engine(tmp_path, desktop)
    monkeypatch.setattr("jarvis.execution.platform_auto.launch_whatsapp_desktop",
                        lambda cfg: {"success": True})
    result = engine.whatsapp_type_draft(
        "Ahmed", "class kal 10 baje hai", phone="923001234567")
    assert result["needs_confirmation"] is True
    assert result["data"]["verified_on_screen"] is True
    assert ("type", "Ahmed") in desktop.calls
    assert ("type", "class kal 10 baje hai") in desktop.calls
    # Nothing sent yet: no Enter, no Send click.
    assert ("press", "enter") not in desktop.calls
    assert ("click_target", "Send") not in desktop.calls
    sent = engine.whatsapp_press_send(body="class kal 10 baje hai")
    assert sent["success"] is True
    assert ("click_target", "Send") in desktop.calls


def test_whatsapp_qr_and_not_found_honest(tmp_path, monkeypatch):
    monkeypatch.setattr("jarvis.execution.platform_auto.launch_whatsapp_desktop",
                        lambda cfg: {"success": False, "reason": "not installed"})
    monkeypatch.setattr("jarvis.execution.platform_auto.open_external",
                        lambda url, cfg: {"success": True})
    qr = FakeDesktop(ocr="Log in to WhatsApp scan the QR code")
    engine, _ = _engine(tmp_path, qr)
    result = engine.whatsapp_type_draft("Ahmed", "hello")
    assert result["success"] is False
    assert "QR" in result["reply"]

    missing = FakeDesktop(fail_targets={"Ahmed"}, ocr="Chats Search")
    engine2, _ = _engine(tmp_path / "b", missing)
    result2 = engine2.whatsapp_type_draft("Ahmed", "hello", phone="")
    assert result2["success"] is False
    assert "nahi mila" in result2["reply"]


def test_whatsapp_multiple_matches_ask(tmp_path, monkeypatch):
    desktop = FakeDesktop()
    desktop.locate_all_text = lambda name: [(1, 1), (2, 200), (3, 400)]
    engine, _ = _engine(tmp_path, desktop)
    monkeypatch.setattr("jarvis.execution.platform_auto.launch_whatsapp_desktop",
                        lambda cfg: {"success": True})
    result = engine.whatsapp_type_draft("Ahmed", "hello")
    assert result["action"] == "whatsapp_ambiguous"
    assert ("type", "hello") not in desktop.calls


def test_execution_steps_and_password_guard(tmp_path):
    desktop = FakeDesktop()
    engine, _ = _engine(tmp_path, desktop)
    ok = engine.run_steps([{"action": "click_text", "target": "Play"},
                           {"action": "type", "text": "hello"},
                           {"action": "press", "key": "enter"}])
    assert ok["success"] is True
    bad = engine.run_steps([{"action": "type", "text": "my password is x"}])
    assert bad["success"] is False


def test_browser_search_recipe(tmp_path, monkeypatch):
    desktop = FakeDesktop()
    engine, _ = _engine(tmp_path, desktop)
    monkeypatch.setattr("jarvis.execution.platform_auto.open_url",
                        lambda url, cfg: {"success": True, "url": url})
    result = engine.browser_search("Hajvery College", open_first=True)
    assert result["success"] is True
    assert ("click_target", "Hajvery College") in desktop.calls


# ---- Router integration -------------------------------------------------------
class FakeOllama:
    async def status(self):
        return {"available": False, "model_present": False}

    async def chat(self, messages, **kw):
        return {"success": False, "reply": ""}


class FakeWeather:
    async def current(self, location=None):
        return {"success": False, "reason": "offline"}


def _router(tmp_path, desktop=None):
    store = ConfigStore(tmp_path)
    store.update({"privacy": {"full_control": True,
                              "desktop_automation": True}})
    return CommandRouter(Database(tmp_path), store, EventHub(), FakeOllama(),
                         FakeWeather(), logging.getLogger("t"),
                         desktop=desktop), store


def test_router_urdu_toggles_and_mini(tmp_path):
    router, store = _router(tmp_path, FakeDesktop())
    r = asyncio.run(router.handle("urdu mein baat karo"))
    assert r["success"] and store.get()["general"]["language"] == "mix"
    r = asyncio.run(router.handle("mini mode off"))
    assert r["data"]["mini_mode"] is False
    r = asyncio.run(router.handle("execution mode off"))
    assert store.get()["general"]["execution_mode"] is False
    r = asyncio.run(router.handle("shukriya"))
    assert "Khushi" in r["reply"]


def test_router_whatsapp_urdu_confirm_gate(tmp_path, monkeypatch):
    desktop = FakeDesktop()
    router, _ = _router(tmp_path, desktop)
    monkeypatch.setattr("jarvis.execution.platform_auto.launch_whatsapp_desktop",
                        lambda cfg: {"success": True})
    cmd = "Ahmed ko WhatsApp par message likho ke class kal 10 baje hai"
    r = asyncio.run(router.handle(cmd))
    assert r["needs_confirmation"] is True
    assert ("press", "enter") not in desktop.calls
    r2 = asyncio.run(router.handle(
        "message Ahmed on whatsapp saying class kal 10 baje hai",
        confirm=True))
    assert r2["success"] is True
    assert ("click_target", "Send") in desktop.calls


def test_version_210(tmp_path):
    client = TestClient(create_app(tmp_path))
    assert client.get("/health").json()["version"] == "2.1.0"


# ---- v2.1.0 expansion: Gmail cursor, WhatsApp call, free image, cloud ----
def test_urdu_call_gmail_image_routing():
    assert normalize_urdu_command("Ahmed ko WhatsApp call karo") == \
        "whatsapp call Ahmed"
    assert normalize_urdu_command("Ahmed ko WhatsApp video call karo") == \
        "whatsapp video call Ahmed"
    assert normalize_urdu_command("meri Gmail check karo") == "read my emails"
    assert normalize_urdu_command("gmail kholo cursor se") == \
        "go to gmail by cursor"
    assert normalize_urdu_command("tasveer banao ek pahar") == \
        "generate image ek pahar"
    assert normalize_urdu_command("yeh likho hello students") == \
        "type hello students"


def test_gmail_cursor_recipe(tmp_path, monkeypatch):
    desktop = FakeDesktop(ocr="Gmail Inbox Compose Primary")
    engine, _ = _engine(tmp_path, desktop)
    monkeypatch.setattr("jarvis.execution.platform_auto.launch_app",
                        lambda name, cfg=None: {"success": True})
    result = engine.go_to("gmail", "https://mail.google.com")
    assert result["success"] is True
    assert result["data"]["verified"] is True
    assert ("type", "https://mail.google.com") in desktop.calls
    assert ("press", "enter") in desktop.calls


def test_whatsapp_call_confirm_gate(tmp_path, monkeypatch):
    desktop = FakeDesktop()
    desktop.locate = lambda label: {"x": 1700, "y": 80}
    engine, _ = _engine(tmp_path, desktop)
    monkeypatch.setattr("jarvis.execution.platform_auto.launch_whatsapp_desktop",
                        lambda cfg: {"success": True})
    result = engine.whatsapp_call("Ahmed")
    assert result["needs_confirmation"] is True
    assert ("click", 1700, 80) not in desktop.calls
    sent = engine.whatsapp_press_call(1700, 80, "Ahmed")
    assert sent["success"] is True
    assert ("click", 1700, 80) in desktop.calls


def test_image_basic_edit_and_honest_generate(tmp_path, monkeypatch):
    from PIL import Image
    from jarvis.images import ImageService
    store = ConfigStore(tmp_path)
    svc = ImageService(store, EventHub(), logging.getLogger("t"))
    src = tmp_path / "in.png"
    Image.new("RGB", (80, 60), (200, 50, 50)).save(src)
    out = svc.basic_edit("grayscale", source=src)
    assert out["success"] and Path(out["path"]).exists()
    out2 = svc.basic_edit("watermark", text="Hajvery")
    assert out2["success"]
    # No runtime/model in test env -> honest free setup message, no key ask.
    gen = svc.generate("a mountain")
    assert gen["success"] is False
    assert "API" in gen["reason"] or "model" in gen["reason"]


def test_cloud_default_off_free():
    from jarvis.cloud import provider
    assert provider({}) == "local"
    assert provider({"ai": {"provider": "openai"}}) == "openai"
    assert provider({"ai": {"provider": "bogus"}}) == "local"


# ---- Security + noise -------------------------------------------------------
def _wav(freq=140, seconds=1.2, rate=16000):
    import io as _io
    import math as _math
    import struct as _struct
    import wave as _wave
    buf = _io.BytesIO()
    with _wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        frames = b"".join(
            _struct.pack("<h", int(9000 * _math.sin(2 * _math.pi * freq * i / rate)
                                   + 3000 * _math.sin(2 * _math.pi * freq * 2.7 * i / rate)))
            for i in range(int(rate * seconds)))
        w.writeframes(frames)
    return buf.getvalue()


def test_pin_hash_lock_rate_limit(tmp_path):
    from jarvis.security import SecurityService
    store = ConfigStore(tmp_path)
    sec = SecurityService(store, EventHub(), logging.getLogger("t"))
    assert sec.set_pin("1234")["success"]
    assert "1234" not in str(store.get()["security"])  # hashed only
    sec.lock()
    assert sec.locked
    for _ in range(5):
        assert not sec.unlock("9999")["success"]
    assert not sec.unlock("1234")["success"]  # lockout window
    sec._lockout_until = 0
    assert sec.unlock("1234")["success"] and not sec.locked


def test_speaker_enroll_verify_threshold(tmp_path):
    from jarvis.security import SecurityService
    store = ConfigStore(tmp_path)
    sec = SecurityService(store, EventHub(), logging.getLogger("t"))
    for _ in range(3):
        assert sec.enroll("Adnan", _wav(140))["success"]
    same = sec.verify_voice(_wav(142))
    assert same["matched"] and same["name"] == "Adnan"
    other = sec.verify_voice(_wav(320))
    assert other["score"] < same["score"]


def test_router_locked_and_unknown_voice(tmp_path):
    from jarvis.security import SecurityService
    desktop = FakeDesktop()
    router, store = _router(tmp_path, desktop)
    sec = SecurityService(store, EventHub(), logging.getLogger("t"))
    sec.set_pin("1234"); sec.lock()
    router.security = sec
    r = asyncio.run(router.handle("open chrome"))
    assert r["action"] == "locked" and not r["success"]
    sec.unlock("1234")
    store.update({"security": {"voice_auth_enabled": True}})
    r = asyncio.run(router.handle("open chrome", speaker_matched=False))
    assert r["action"] == "voice_auth" and not r["success"]
    r = asyncio.run(router.handle("lock jarvis"))
    assert r["data"]["locked"] is True
