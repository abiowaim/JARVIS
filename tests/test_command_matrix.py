"""Full deterministic command-matrix QA with realistic voice transcripts.
Platform/email/weather are mocked; every family must succeed (or confirm-gate)
with a professional reply — no allowlist/raw-error dead ends."""
import pytest


@pytest.fixture()
def qa(client, monkeypatch):
    app = client.app
    from jarvis import platform_auto
    opened = {}
    monkeypatch.setattr(platform_auto, "open_url",
                        lambda url, cfg=None: opened.update(url=url) or {"success": True, "url": url})
    monkeypatch.setattr(platform_auto, "open_external",
                        lambda url, cfg=None: opened.update(url=url) or {"success": True, "url": url})
    monkeypatch.setattr(platform_auto, "launch_app",
                        lambda name, cfg=None: opened.update(app=name) or {"success": True, "app": name})
    monkeypatch.setattr(platform_auto, "send_media_key",
                        lambda action, cfg=None: opened.update(media=action) or {"success": True, "action": action})
    monkeypatch.setattr(platform_auto, "set_volume",
                        lambda pct, cfg=None: opened.update(volume=pct) or {"success": True, "volume_percent": pct})
    monkeypatch.setattr(platform_auto, "power_action",
                        lambda action, cfg=None: opened.update(power=action) or {"success": True, "action": action})
    monkeypatch.setattr(platform_auto, "close_app",
                        lambda name, cfg=None: opened.update(closed=name) or {"success": True, "app": name})

    async def fake_weather(latitude=None, longitude=None, location=None):
        return {"success": True, "location": location or "Lahore", "condition": "Clear sky",
                "temperature": 24, "humidity": 40, "wind_speed": 8, "units": "metric", "cached": False}
    monkeypatch.setattr(app.state.weather, "current", fake_weather)
    monkeypatch.setattr(app.state.router.email, "fetch_latest", lambda count=5: {
        "success": True, "messages": [
            {"from": "Ali", "from_address": "ali@x.com", "subject": "Meeting",
             "date": "", "snippet": "Tomorrow at 5"}]})
    monkeypatch.setattr(app.state.router.email, "configured", lambda: True)
    monkeypatch.setattr(app.state.router.email, "send",
                        lambda to, subject, body: {"success": True, "to": to})
    client.put("/api/config", json={"privacy": {"full_control": True},
                                    "general": {"execution_mode": False}})  # cursor recipes: test_v210
    app.state.db.create("memories", {"content": "my car is white", "category": "general", "pinned": 0})
    client.put("/api/accounts", json={"contacts": [
        {"name": "Ahmed", "email": "ahmed@example.com", "phone": "0345 1234567"}]})
    return client, opened


def cmd(client, text, **kw):
    return client.post("/api/command", json={"text": text, **kw}).json()


CASES = [
    # (transcript, expected action or None, needs_confirmation)
    ("Jarvis, open Chrome", "open_app", False),
    ("open visual studio code", "open_app", False),
    ("please open chess.com", "open_website", False),
    ("open chess dot com", "open_website", False),
    ("open chess", "open_website", False),
    ("open youtube", "open_website", False),
    ("open gmail", "open_website", False),
    ("play despacito on youtube", "play_youtube", False),
    ("play that specific video lofi beats", "play_youtube", False),
    ("play despacito on spotify", "play_spotify", False),
    ("search for best laptops", "search_web", False),
    ("volume up", "volume", False),
    ("turn down the volume", "volume", False),
    ("mute", "volume", False),
    ("set volume to 50 percent", "volume", False),
    ("pause the music", "media", False),
    ("next track", "media", False),
    ("previous track", "media", False),
    ("what time is it", "time", False),
    ("what's the date today", "date", False),
    ("battery percentage", "battery", False),
    ("system status", "system_status", False),
    ("what's the weather in Lahore", "weather", False),
    ("remember that my car is white", "remember", False),
    ("what do you remember about car", "recall", False),
    ("note buy cables", "note", False),
    ("add buy milk to my to-do list", "todo", False),
    ("remind me in 10 minutes to stretch", "reminder", False),
    ("set a timer for 5 minutes", "timer", False),
    ("calculate 15 percent of 240", "calculate", False),
    ("convert 10 km to miles", "convert", False),
    ("read my emails", "email_read", False),
    ("check my inbox", "email_read", False),
    ("email Ahmed saying I am coming", "email_send", True),
    ("message Ahmed on WhatsApp saying I am coming", "whatsapp_message", False),
    ("message Ahmed saying hello", "whatsapp_message", False),
    ("call Ahmed", "call", False),
    ("lock my computer", "power", True),
    ("shut down my laptop", "power", True),
    ("close chrome", "close_app", True),
    ("forget about car", "forget", True),
    ("help", "help", False),
    ("are you there", "greeting", False),
    ("turn on camera", "camera_toggle", False),
]


@pytest.mark.parametrize("transcript,action,confirm", CASES)
def test_command_matrix(qa, transcript, action, confirm):
    client, _opened = qa
    r = cmd(client, transcript)
    assert r["action"] == action, (transcript, r)
    assert bool(r.get("needs_confirmation")) is confirm, (transcript, r)
    if not confirm:
        assert r["success"] is True, (transcript, r)
    assert r["reply"] and "allowlist" not in r["reply"].lower(), (transcript, r)


def test_confirmed_actions_execute(qa):
    client, opened = qa
    assert cmd(client, "email Ahmed saying hi", confirm=True)["success"] is True
    assert cmd(client, "lock my computer", confirm=True)["success"] is True
    assert opened.get("power") == "lock"
    assert cmd(client, "close chrome", confirm=True)["success"] is True
