"""v2.0.9: HUD redesign backend bits — Crimson/JARVIS theme voice routing,
config persistence, help text, version."""
import pytest


def cmd(client, text, **kw):
    return client.post("/api/command", json={"text": text, **kw}).json()


@pytest.mark.parametrize("phrase", [
    "activate crimson mode",
    "crimson mode",
    "switch to crimson mode",
    "enable red mode",
    "Jarvis, activate crimson mode",
])
def test_crimson_mode_routes_and_persists(client, phrase):
    res = cmd(client, phrase)
    assert res["success"] is True
    assert res["action"] == "theme"
    assert res["data"]["theme"] == "crimson"
    assert "Crimson" in res["reply"]
    cfg = client.get("/api/config").json()
    assert cfg["appearance"]["theme_mode"] == "crimson"


@pytest.mark.parametrize("phrase", [
    "jarvis mode",
    "activate jarvis mode",
    "switch to cyan mode",
    "classic mode",
])
def test_jarvis_mode_routes_back(client, phrase):
    cmd(client, "activate crimson mode")
    res = cmd(client, phrase)
    assert res["success"] is True
    assert res["data"]["theme"] == "jarvis"
    cfg = client.get("/api/config").json()
    assert cfg["appearance"]["theme_mode"] == "jarvis"


def test_bare_colour_word_is_not_a_theme_command(client):
    # "red" alone must not flip the interface (could be part of other speech).
    res = cmd(client, "red")
    assert res.get("action") != "theme"


def test_help_mentions_crimson_mode(client):
    res = cmd(client, "what can you do")
    assert "crimson mode" in res["reply"].lower()
    assert "lecture" in res["reply"].lower()


def test_version_is_209(client):
    health = client.get("/health").json()
    assert health["version"] == "2.1.0"


# ---- Always-available: defaults + migration (v2.0.9) -----------------------
import json as _json
import sys as _sys
from pathlib import Path as _Path

_sys.path.insert(0, str(_Path(__file__).resolve().parent.parent / "backend"))
from jarvis.state import ConfigStore, DEFAULT_CONFIG  # noqa: E402


def test_new_install_defaults_always_available(tmp_path):
    store = ConfigStore(tmp_path)  # no config file = new install
    g = store.get()["general"]
    assert g["autostart"] is True
    assert g["minimize_to_tray"] is True
    assert g["close_to_tray"] is True
    assert g["auto_listen"] is True
    assert g["ready_greeting"] is False  # optional, default off
    assert DEFAULT_CONFIG["general"]["autostart"] is True


def test_existing_install_without_autostart_choice_stays_off(tmp_path):
    # Old config (pre-v2.0.9): no general section at all. Respect the old
    # behaviour — do not silently enable Start-with-Windows.
    (tmp_path / "config.json").write_text(_json.dumps(
        {"setup_complete": True, "privacy": {"full_control": True}}))
    g = ConfigStore(tmp_path).get()["general"]
    assert g["autostart"] is False
    assert g["close_to_tray"] is True       # matches old close behaviour
    assert g["minimize_to_tray"] is True
    assert g["auto_listen"] is True         # permission-gated in UI
    assert g["ready_greeting"] is False


def test_existing_explicit_choices_preserved(tmp_path):
    (tmp_path / "config.json").write_text(_json.dumps({
        "setup_complete": True,
        "general": {"autostart": True, "close_to_tray": False,
                    "ready_greeting": True},
        "appearance": {"theme_mode": "crimson"},
        "privacy": {"full_control": True},
    }))
    cfg = ConfigStore(tmp_path).get()
    assert cfg["general"]["autostart"] is True
    assert cfg["general"]["close_to_tray"] is False
    assert cfg["general"]["ready_greeting"] is True
    assert cfg["appearance"]["theme_mode"] == "crimson"
    assert cfg["privacy"]["full_control"] is True


def test_existing_autostart_off_preserved(tmp_path):
    (tmp_path / "config.json").write_text(_json.dumps(
        {"setup_complete": True, "general": {"autostart": False}}))
    assert ConfigStore(tmp_path).get()["general"]["autostart"] is False


def test_settings_survive_reload(tmp_path):
    store = ConfigStore(tmp_path)
    store.update({"general": {"autostart": False, "ready_greeting": True},
                  "appearance": {"theme_mode": "crimson"}})
    reloaded = ConfigStore(tmp_path).get()
    assert reloaded["general"]["autostart"] is False
    assert reloaded["general"]["ready_greeting"] is True
    assert reloaded["appearance"]["theme_mode"] == "crimson"
