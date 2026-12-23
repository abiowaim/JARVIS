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
    assert health["version"] == "2.0.9"
