"""Backend test suite: router, memory, config, telemetry, gestures, auth,
weather parsing, Ollama offline handling, calculator safety."""
import asyncio
import math

import httpx
import pytest

from conftest import HEADERS, TOKEN
from jarvis.commands import convert_units, parse_reminder, safe_eval
from jarvis.services import WeatherService, parse_weather
from jarvis.state import ConfigStore
from jarvis.vision import SwipeDetector, TwoHandZoom, classify_gesture


# ---- auth / health / telemetry ---------------------------------------------
def test_health_no_auth(client):
    r = client.get("/health", headers={"X-Jarvis-Token": ""})
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_auth_rejection(client):
    assert client.get("/api/telemetry", headers={"X-Jarvis-Token": "wrong"}).status_code == 401
    assert client.get("/api/config", headers={"X-Jarvis-Token": ""}).status_code == 401
    assert client.post("/api/command", json={"text": "hi"},
                       headers={"X-Jarvis-Token": "nope"}).status_code == 401


def test_telemetry_shape(client):
    data = client.get("/api/telemetry").json()
    for key in ("cpu_percent", "memory", "disk", "battery", "uptime_seconds", "network"):
        assert key in data
    assert 0 <= data["memory"]["percent"] <= 100
    assert data["memory"]["total"] > 0


# ---- memory / notes / reminders / todos CRUD --------------------------------
def test_memory_crud_search_pin(client):
    created = client.post("/api/memory", json={"content": "Adnan likes green tea",
                                               "category": "preferences", "pinned": True})
    assert created.status_code == 201
    item = created.json()
    assert item["pinned"] is True
    assert client.get("/api/memory", params={"search": "green tea"}).json()["items"]
    assert client.get("/api/memory", params={"category": "preferences"}).json()["items"]
    assert client.get("/api/memory", params={"pinned": True}).json()["items"]
    updated = client.put(f"/api/memory/{item['id']}", json={"content": "Adnan likes mint tea"})
    assert updated.json()["content"].endswith("mint tea")
    assert client.delete(f"/api/memory/{item['id']}").json()["deleted"] is True
    assert client.get(f"/api/memory/{item['id']}").status_code == 404


def test_notes_reminders_todos_crud(client):
    note = client.post("/api/notes", json={"title": "Idea", "content": "Build JARVIS"}).json()
    assert client.get("/api/notes", params={"search": "JARVIS"}).json()["items"][0]["id"] == note["id"]
    rem = client.post("/api/reminders",
                      json={"text": "stretch", "due_at": "2999-01-01T00:00:00+00:00"}).json()
    assert client.put(f"/api/reminders/{rem['id']}", json={"done": True}).json()["done"] is True
    todo = client.post("/api/todos", json={"text": "Ship v2", "priority": "high"}).json()
    assert client.patch(f"/api/todos/{todo['id']}", json={"done": True}).json()["done"] is True
    assert client.delete(f"/api/todos/{todo['id']}").json()["deleted"] is True


# ---- config persistence ------------------------------------------------------
def test_config_defaults_and_persistence(client, tmp_path):
    cfg = client.get("/api/config").json()
    assert cfg["ai"]["model"] == "qwen2.5:3b-instruct"
    assert cfg["ai"]["ollama_url"] == "http://127.0.0.1:11434"
    assert cfg["user"]["address_form"] == "Sir"
    assert cfg["voice"]["wake_word"] == "Jarvis"
    assert cfg["privacy"]["desktop_automation"] is False
    client.put("/api/config", json={"user": {"name": "Adnan"}, "weather": {"units": "imperial"}})
    reloaded = ConfigStore(tmp_path).get()
    assert reloaded["weather"]["units"] == "imperial"
    assert reloaded["ai"]["model"] == "qwen2.5:3b-instruct"  # defaults preserved


# ---- command router -----------------------------------------------------------
def cmd(client, text, **kw):
    return client.post("/api/command", json={"text": text, **kw}).json()


def test_command_greeting_time_help(client):
    assert "hazir, Sir" in cmd(client, "Jarvis, are you there?")["reply"]  # v2.1.0 Roman Urdu default
    assert cmd(client, "what time is it")["action"] == "time"
    assert cmd(client, "what is the date")["action"] == "date"
    assert "WhatsApp" in cmd(client, "help")["reply"]  # v2.1.0 concise help


def test_command_remember_recall_forget(client):
    assert cmd(client, "remember that the wifi password hint is on the router")["success"]
    recalled = cmd(client, "what do you remember about wifi")
    assert "wifi" in recalled["reply"]
    assert cmd(client, "forget about wifi")["needs_confirmation"] is True
    assert cmd(client, "forget about wifi", confirm=True)["data"]["deleted"] >= 1


def test_command_note_reminder_timer(client):
    assert cmd(client, "note: buy cables")["action"] == "note"
    r = cmd(client, "remind me in 10 minutes to stretch")
    assert r["success"] and r["data"]["reminder"]["text"] == "stretch"
    r2 = cmd(client, "remind me tomorrow at 5 PM to call Ali")
    assert r2["success"] and "call Ali" in r2["data"]["reminder"]["text"]
    t = cmd(client, "set a timer for 5 minutes")
    assert t["success"] and t["data"]["timer"]["duration_seconds"] == 300


def test_command_power_needs_confirmation(client):
    r = cmd(client, "shutdown")
    assert r["needs_confirmation"] is True and r["success"] is False
    r2 = cmd(client, "shutdown", confirm=True)
    # On Linux (or with automation disabled) it must fail safely, never crash.
    assert r2["success"] is False and r2["reply"]


def test_command_open_app_gated_and_allowlist(client):
    r = cmd(client, "open chrome")
    assert r["success"] is False  # desktop_automation defaults to False
    assert "disabled" in r["reply"].lower()
    assert cmd(client, "open notepadplusplus-xyz")["success"] is False
    assert cmd(client, "open youtube")["action"] == "open_website"


def test_command_camera_toggle(client):
    r = cmd(client, "turn on camera")
    assert r["success"] and r["data"]["enabled"] is True
    assert client.get("/api/config").json()["camera"]["enabled"] is True
    assert cmd(client, "turn off the microphone")["data"]["enabled"] is False


def test_command_unknown_ollama_offline(client):
    r = cmd(client, "explain quantum entanglement in haiku form please")
    assert r["success"] is False
    assert "Settings" in r["reply"] and "Sir" in r["reply"]


def test_command_calculate_and_convert(client):
    assert cmd(client, "what is 15% of 240")["data"]["value"] == pytest.approx(36)
    assert cmd(client, "convert 100 celsius to fahrenheit")["data"]["value"] == pytest.approx(212)
    assert cmd(client, "convert 1 mile to km")["data"]["value"] == pytest.approx(1.609344, rel=1e-4)


# ---- calculator safety ---------------------------------------------------------
def test_calculator_safety():
    assert safe_eval("2 + 3 * 4") == 14
    assert safe_eval("sqrt(16) + pi") == pytest.approx(4 + math.pi)
    for bad in ("__import__('os').system('id')", "open('/etc/passwd')", "1;2", "x + 1",
                "[1,2][0]", "9**9999", "(lambda: 1)()"):
        with pytest.raises((ValueError, OverflowError, SyntaxError)):
            safe_eval(bad)


def test_unit_conversion():
    assert convert_units(0, "celsius", "fahrenheit") == 32
    assert convert_units(1000, "g", "kg") == pytest.approx(1)
    with pytest.raises(ValueError):
        convert_units(1, "kg", "km")


def test_parse_reminder_variants():
    due, what = parse_reminder("remind me in 2 hours to drink water")
    assert what == "drink water" and due is not None
    due2, what2 = parse_reminder("remind me tomorrow at 9 AM to submit report")
    assert what2 == "submit report"
    assert parse_reminder("remind me sometime") is None


# ---- gesture classifier (synthetic landmarks) ----------------------------------
def make_hand(extended=("index", "middle", "ring", "pinky"), thumb=True, pinch=False):
    """Build 21 landmarks: wrist at (0.5, 0.9); extended fingers point up."""
    lm = [(0.5, 0.9)] * 21
    bases = {"index": (0.42, 0.62), "middle": (0.5, 0.6), "ring": (0.58, 0.62), "pinky": (0.65, 0.66)}
    idx = {"index": (5, 6, 7, 8), "middle": (9, 10, 11, 12), "ring": (13, 14, 15, 16), "pinky": (17, 18, 19, 20)}
    for name, (mcp, pip, dip, tip) in idx.items():
        x, y = bases[name]
        lm[mcp] = (x, y)
        if name in extended:
            lm[pip] = (x, y - 0.12); lm[dip] = (x, y - 0.2); lm[tip] = (x, y - 0.28)
        else:  # folded back toward palm
            lm[pip] = (x, y - 0.08); lm[dip] = (x, y - 0.04); lm[tip] = (x, y + 0.02)
    lm[1] = (0.4, 0.78); lm[2] = (0.34, 0.7); lm[3] = (0.3, 0.62)
    lm[4] = (0.26, 0.52) if thumb else (0.42, 0.72)
    if pinch:
        lm[8] = (0.27, 0.53)  # index tip next to thumb tip
        lm[7] = (0.32, 0.56); lm[6] = (0.38, 0.6)
    return lm


def test_gestures():
    assert classify_gesture(make_hand())["gesture"] == "open_palm"
    assert classify_gesture(make_hand(extended=(), thumb=False))["gesture"] == "fist"
    assert classify_gesture(make_hand(extended=("index", "middle"), thumb=False))["gesture"] == "victory"
    assert classify_gesture(make_hand(extended=(), thumb=True))["gesture"] == "thumbs_up"
    assert classify_gesture(make_hand(extended=("middle", "ring", "pinky"), pinch=True))["gesture"] == "pinch"
    assert classify_gesture(make_hand(extended=("index",), thumb=False))["gesture"] == "point"
    assert classify_gesture([])["gesture"] == "none"


def test_swipe_and_zoom():
    swipe = SwipeDetector()
    assert swipe.update(0.2, ts=0.0) is None
    assert swipe.update(0.55, ts=0.3) == "swipe_right"
    swipe2 = SwipeDetector()
    swipe2.update(0.8, ts=0.0)
    assert swipe2.update(0.4, ts=0.3) == "swipe_left"
    zoom = TwoHandZoom()
    hand_a, hand_b = make_hand(), [(x + 0.2, y) for x, y in make_hand()]
    assert zoom.update(hand_a, hand_b)["gesture"] == "zoom_baseline"
    far_b = [(x + 0.45, y) for x, y in make_hand()]
    assert zoom.update(hand_a, far_b)["gesture"] == "zoom_in"


# ---- weather parsing + offline cache -------------------------------------------
SAMPLE_WEATHER = {
    "current": {"temperature_2m": 31.2, "apparent_temperature": 34.0, "relative_humidity_2m": 55,
                "weather_code": 1, "wind_speed_10m": 12.5, "is_day": 1, "time": "2026-12-23T10:00"},
    "daily": {"time": ["2026-12-23", "2026-12-24"], "weather_code": [1, 61],
              "temperature_2m_max": [33.0, 29.0], "temperature_2m_min": [18.0, 17.0],
              "precipitation_probability_max": [10, 80]},
}


def test_weather_parsing():
    parsed = parse_weather(SAMPLE_WEATHER, location="Lahore")
    assert parsed["temperature"] == 31.2
    assert parsed["condition"] == "Mainly clear"
    assert parsed["daily"][1]["condition"] == "Light rain"
    assert parsed["cached"] is False


def test_weather_service_mock_transport(tmp_path):
    def handler(request: httpx.Request) -> httpx.Response:
        if "geocoding" in str(request.url):
            return httpx.Response(200, json={"results": [
                {"name": "Lahore", "country": "Pakistan", "admin1": "Punjab",
                 "latitude": 31.55, "longitude": 74.34}]})
        return httpx.Response(200, json=SAMPLE_WEATHER)

    service = WeatherService(tmp_path, ConfigStore(tmp_path), transport=httpx.MockTransport(handler))
    result = asyncio.run(service.current(location="Lahore"))
    assert result["success"] and result["temperature"] == 31.2
    assert (tmp_path / "weather_cache.json").exists()
    search = asyncio.run(service.search("Lahore"))
    assert search["results"][0]["latitude"] == 31.55


def test_weather_offline_fallback(client):
    r = client.get("/api/weather").json()
    assert r["success"] is False and "cache" in r["reason"]


# ---- Ollama offline --------------------------------------------------------------
def test_ollama_offline_status_and_chat(client):
    status = client.get("/api/ai/status").json()
    assert status["available"] is False and status["default_model"] == "qwen2.5:3b-instruct"
    assert "Ollama" in status["detail"]
    body = client.post("/api/ai/chat", json={"message": "hello"}).text
    assert "error" in body and "installed yet" in body
    pull = client.post("/api/ai/pull", json={"consent": False})
    assert pull.status_code == 403  # consent-gated
    pull2 = client.post("/api/ai/pull", json={"consent": True})
    assert pull2.status_code == 503  # Ollama offline


def test_ai_tools_schema(client):
    tools = client.get("/api/ai/tools").json()["tools"]
    assert any(t["function"]["name"] == "remember" for t in tools)


# ---- voice / vision / diagnostics / setup -----------------------------------------
def test_voice_vision_status(client):
    voice = client.get("/api/voice/status").json()
    assert "stt" in voice and "tts" in voice and "wake_word" in voice
    if not voice["stt"]["available"]:
        r = client.post("/api/voice/transcribe", files={"file": ("a.wav", b"RIFF", "audio/wav")})
        assert r.status_code == 503 and r.json()["success"] is False
    vision = client.get("/api/vision/status").json()
    assert "opencv" in vision and "mediapipe" in vision
    classified = client.post("/api/vision/classify", json={"landmarks": make_hand()}).json()
    assert classified["gesture"] == "open_palm"


def test_diagnostics_and_setup(client):
    diag = client.get("/api/diagnostics").json()
    names = {c["name"] for c in diag["checks"]}
    assert {"python", "database_writable", "config_integrity", "disk_space",
            "ollama_reachable", "model_present", "cryptography:fernet"} <= names
    assert all("ok" in c and "detail" in c for c in diag["checks"])
    setup = client.get("/api/setup/status").json()
    assert setup["hardware"]["ram_total_gb"] > 0 and setup["setup_complete"] is False
    assert client.post("/api/setup/complete").json()["setup_complete"] is True
    assert client.get("/api/setup/status").json()["setup_complete"] is True


# ---- websocket ---------------------------------------------------------------------
def test_websocket_telemetry_and_auth(client):
    with client.websocket_connect(f"/ws?token={TOKEN}") as ws:
        first = ws.receive_json()
        assert first["type"] == "connected"
        second = ws.receive_json()
        assert second["type"] in ("telemetry", "log")
    saved = client.headers.pop("X-Jarvis-Token")
    try:
        with pytest.raises(Exception):
            with client.websocket_connect("/ws?token=wrong") as ws:
                ws.receive_json()
    finally:
        client.headers["X-Jarvis-Token"] = saved


# ---- v2.0.4: AI speed payload, email/message/call ---------------------------
def test_chat_payload_fast_no_tools_think_off(client, app):
    from jarvis.services import trim_history
    ollama = app.state.ollama
    msgs = [{"role": "system", "content": "sys"}] + [
        {"role": "user" if i % 2 == 0 else "assistant", "content": f"m{i}"} for i in range(30)]
    payload = ollama.build_payload(msgs, model="qwen3.5:4b")
    assert "tools" not in payload
    assert payload["think"] is False
    assert payload["keep_alive"] == "60m"
    assert payload["options"]["num_ctx"] == 2048
    assert payload["options"]["num_predict"] == 80  # v2.1.0 concise anti-yapper
    assert payload["options"]["num_thread"] >= 1
    assert len(payload["messages"]) == 9  # system + last 4 turns (v2.0.5)
    assert trim_history(msgs)[0]["role"] == "system"
    fast = ollama.build_payload(msgs, model="qwen2.5:3b-instruct")
    assert "think" not in fast


def test_accounts_helpers():
    from jarvis.accounts import normalize_phone, resolve_contact, whatsapp_url
    assert normalize_phone("0345 1234567") == "923451234567"
    assert normalize_phone("+92 345 1234567") == "923451234567"
    assert whatsapp_url("0345 1234567", "hi there") == "https://wa.me/923451234567?text=hi%20there"
    cfg = {"contacts": [{"name": "Ahmed Khan", "email": "a@x.com", "phone": "03451234567"}]}
    assert resolve_contact(cfg, "ahmed")["email"] == "a@x.com"
    assert resolve_contact(cfg, "nobody") is None


def test_email_not_configured_and_contacts(client):
    r = cmd(client, "read my emails")
    assert r["success"] is False and "Settings, Accounts" in r["reply"]
    r = cmd(client, "email Ahmed saying hello")
    assert r["success"] is False and "don't have an email" in r["reply"]
    # save contact + account via API (password falls back or keyring; either ok)
    resp = client.put("/api/accounts", json={
        "accounts": {"email_address": "me@gmail.com", "email_password": "app-pw"},
        "contacts": [{"name": "Ahmed", "email": "ahmed@example.com", "phone": "0345 1234567"}]})
    assert resp.status_code == 200
    body = resp.json()
    assert body["has_password"] is True and "email_password" not in body["accounts"]
    assert body["contacts"][0]["name"] == "Ahmed"
    # sending requires confirmation first
    r = cmd(client, "email Ahmed saying I am coming")
    assert r["needs_confirmation"] is True and "ahmed@example.com" in r["reply"]


def test_whatsapp_and_call_open_links(client, monkeypatch):
    from jarvis import platform_auto
    opened = {}
    monkeypatch.setattr(platform_auto, "open_external",
                        lambda url, cfg=None: opened.update(url=url) or {"success": True, "url": url})
    client.put("/api/accounts", json={"contacts": [
        {"name": "Ahmed", "email": "", "phone": "0345 1234567"}]})
    r = cmd(client, "message Ahmed on WhatsApp saying I am coming")
    assert r["success"] is True and opened["url"].startswith("https://wa.me/923451234567?text=")
    assert "press send" in r["reply"]
    r = cmd(client, "call Ahmed")
    assert r["success"] is True and opened["url"] == "whatsapp://call?phone=923451234567"
    assert "can't place phone-network calls myself" in r["reply"]
    r = cmd(client, "call Nobody")
    assert r["success"] is False


def test_full_control_cascade_and_confirmations(client):
    saved = client.put("/api/config", json={"privacy": {"full_control": True}}).json()
    assert saved["privacy"]["desktop_automation"] is True
    assert saved["privacy"]["microphone_permission"] is True
    assert saved["privacy"]["camera_permission"] is True
    saved = client.put("/api/config", json={"privacy": {"full_control": False}}).json()
    assert saved["privacy"]["desktop_automation"] is False
    # destructive actions still confirm
    cmd(client, "remember my bike is blue")
    r = cmd(client, "forget bike")
    assert r["needs_confirmation"] is True
    r = cmd(client, "close chrome")
    assert r["needs_confirmation"] is True


def test_setup_wizard_not_reshown_on_upgrade(tmp_path):
    import json as _json
    from jarvis.state import ConfigStore
    (tmp_path / "config.json").write_text(_json.dumps(
        {"ai": {"model": "qwen3.5:4b"}, "privacy": {"desktop_automation": True}}))
    store = ConfigStore(tmp_path)
    assert store.get()["setup_complete"] is True  # existing install = upgrade
    fresh = ConfigStore(tmp_path / "fresh")
    assert fresh.get()["setup_complete"] is False  # true first run


def test_play_youtube_spotify(client, monkeypatch):
    from jarvis import platform_auto
    opened = {}
    monkeypatch.setattr(platform_auto, "open_external",
                        lambda url, cfg=None: opened.update(url=url) or {"success": True, "url": url})
    r = cmd(client, "play lofi beats on spotify")
    assert r["action"] == "play_spotify" and "open.spotify.com/search/lofi" in opened["url"]
    # YouTube extraction falls back to search page when fetch fails (offline here)
    r = cmd(client, "play funny cats on youtube")
    assert r["action"] == "play_youtube" and "youtube.com" in opened["url"]


def test_open_websites_never_dead_end(client, monkeypatch):
    from jarvis import platform_auto
    from jarvis.commands import resolve_open_url
    assert resolve_open_url("chess.com") == "https://chess.com"
    assert resolve_open_url("chess dot com") == "https://chess.com"
    assert resolve_open_url("chess.com website") == "https://chess.com"
    assert resolve_open_url("www.chess.com") == "https://www.chess.com"
    assert resolve_open_url("chess") == "https://www.chess.com"
    assert resolve_open_url("youtube") == "https://www.youtube.com"
    assert resolve_open_url("sub.domain.pk") == "https://sub.domain.pk"
    opened = {}
    monkeypatch.setattr(platform_auto, "open_url",
                        lambda url, cfg=None: opened.update(url=url) or {"success": True, "url": url})
    for phrase, expect in [
        ("open chess.com", "https://chess.com"),
        ("open chess dot com", "https://chess.com"),
        ("open chess", "https://www.chess.com"),
        ("open youtube", "https://www.youtube.com"),
        ("open some random site name", "google.com/search"),
        ("open zzzunknownthing", "https://www.zzzunknownthing.com"),
    ]:
        r = cmd(client, phrase)
        assert r["success"] is True, (phrase, r)
        assert expect in opened["url"], (phrase, opened)
