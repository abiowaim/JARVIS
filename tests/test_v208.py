"""v2.0.8: move-mouse routing, email/WhatsApp draft flows (mocked IMAP),
WhatsApp screen-read honesty, SEO audit fixture, content save, lecture topics."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from jarvis.commands import CommandRouter  # noqa: E402
from jarvis.content import analyze_html, audit_markdown, save_content  # noqa: E402
from jarvis.lecture import fallback_lecture  # noqa: E402
from jarvis.state import build_system_prompt  # noqa: E402


def cmd(client, text, **kw):
    return client.post("/api/command", json={"text": text, **kw}).json()


class FakeDesktop:
    def __init__(self):
        self.calls = []

    def demo_move(self):
        self.calls.append("demo")
        return {"success": True, "action": "demo_move"}

    def screen_size(self):
        return (1920, 1080)

    def move_to(self, x, y):
        self.calls.append(("move", x, y))
        return {"success": True}

    def position(self):
        return (960, 540)

    def scroll(self, clicks):
        self.calls.append(("scroll", clicks))
        return {"success": True}

    def type_text(self, text):
        self.calls.append(("type", text))
        return {"success": True}

    def click_target(self, target, button="left", clicks=1):
        self.calls.append(("click", target, button, clicks))
        return {"success": True}

    def click(self):
        self.calls.append("click_here")
        return {"success": True}

    def press(self, key):
        self.calls.append(("press", key))
        return {"success": True}

    def hotkey(self, *keys):
        self.calls.append(("hotkey", keys))
        return {"success": True}

    def drag_to(self, x, y):
        self.calls.append(("drag", x, y))
        return {"success": True}

    def locate(self, target):
        return {"x": 100, "y": 200}


@pytest.fixture()
def v208(client, monkeypatch, tmp_path):
    app = client.app
    from jarvis import platform_auto
    opened = {}
    monkeypatch.setattr(
        platform_auto, "open_external",
        lambda url, cfg=None: opened.update(url=url) or {"success": True, "url": url})
    monkeypatch.setattr(
        platform_auto, "open_url",
        lambda url, cfg=None: opened.update(url=url) or {"success": True, "url": url})
    monkeypatch.setenv("JARVIS_DOCUMENTS_DIR", str(tmp_path))
    client.put("/api/config", json={"privacy": {"full_control": True,
                                                "desktop_automation": True}})
    client.put("/api/accounts", json={"contacts": [
        {"name": "Ahmed", "email": "ahmed@example.com", "phone": "0345 1234567"}]})
    desktop = FakeDesktop()
    app.state.router.desktop = desktop
    app.state.router.whatsapp_wait_s = 0
    sent = {}
    monkeypatch.setattr(app.state.router.email, "fetch_latest", lambda count=5: {
        "success": True, "messages": [
            {"from": "Ahmed Khan", "from_address": "ahmed@example.com",
             "subject": "Admission fees", "date": "",
             "snippet": "What is the fee?", "body": "Assalam o alaikum, what is the fee for digital marketing?"},
            {"from": "Ali", "from_address": "ali@x.com", "subject": "Meeting",
             "date": "", "snippet": "Tomorrow at 5", "body": "Meeting tomorrow."}]})
    monkeypatch.setattr(app.state.router.email, "configured", lambda: True)
    monkeypatch.setattr(
        app.state.router.email, "send",
        lambda to, subject, body: sent.update(to=to, subject=subject, body=body)
        or {"success": True, "to": to})

    async def fake_status():
        return {"available": True, "model_present": True,
                "default_model": "fake", "models": ["fake"]}

    async def fake_chat(messages, model=None, **gen):
        return {"success": True,
                "reply": "Dear Ahmed, thank you. The fee details are on WhatsApp. Best regards."}

    monkeypatch.setattr(app.state.ollama, "status", fake_status)
    monkeypatch.setattr(app.state.ollama, "chat", fake_chat)
    return client, opened, desktop, sent, tmp_path


# --- 1. move-mouse gap ----------------------------------------------------

@pytest.mark.parametrize("text", [
    "move my mouse", "move the mouse", "wiggle my mouse", "shake the cursor",
    "show me you can control my mouse", "move mouse to center",
    "move my mouse to top left", "move mouse left", "scroll down",
    "scroll up a little", "scroll to bottom", "type hello students",
    "click the Play button", "double click the file", "press enter",
    "press ctrl and c", "select all",
])
def test_desktop_phrasings_route_deterministically(v208, text):
    client, _o, desktop, _s, _t = v208
    r = cmd(client, text)
    assert r["action"] == "desktop", (text, r)
    assert r["success"] is True, (text, r)
    assert desktop.calls, text


def test_move_mouse_permission_off_explains_switch(v208):
    client, _o, _d, _s, _t = v208
    client.put("/api/config", json={"privacy": {"full_control": False,
                                                "desktop_automation": False}})
    r = cmd(client, "move my mouse")
    assert r["success"] is False and "Full control" in r["reply"]


def test_capability_question_never_refuses(v208):
    client, *_ = v208
    r = cmd(client, "can you move my mouse")
    assert r["action"] == "capability" and "Yes" in r["reply"]
    r = cmd(client, "what can you do")
    assert r["action"] == "help"
    for word in ("mouse", "WhatsApp", "SEO audit", "blog post", "Lecture"):
        assert word in r["reply"]


def test_system_prompt_knows_abilities():
    prompt = build_system_prompt({})
    assert "mouse" in prompt and "NEVER say" in prompt
    # Old saved prompt gets capabilities appended, custom text preserved.
    prompt = build_system_prompt({"ai": {"system_prompt": "Be brief."}})
    assert prompt.startswith("Be brief.") and "WhatsApp" in prompt


def test_is_desktop_command_coverage():
    for text in ("move my mouse", "scroll down", "click save", "type hi"):
        assert CommandRouter.is_desktop_command(text)
    # Content writing is NOT keyboard typing.
    assert not CommandRouter.is_desktop_command("write a blog post about seo")
    assert not CommandRouter.is_desktop_command("write an email to ahmed")


# --- 2. email read + draft reply ------------------------------------------

def test_email_draft_reply_confirm_sends_exact_draft(v208):
    client, _o, _d, sent, _t = v208
    r = cmd(client, "draft a reply to Ahmed's email saying fees are shared on WhatsApp")
    assert r["action"] == "email_draft_reply" and r["needs_confirmation"]
    assert "Dear Ahmed" in r["reply"] and "Shall I send" in r["reply"]
    assert not sent  # nothing sent before confirmation (confidential rule)
    r2 = cmd(client, "draft a reply to Ahmed's email saying fees are shared on WhatsApp",
             confirm=True)
    assert r2["success"] is True and r2["action"] == "email_reply_send"
    assert sent["to"] == "ahmed@example.com"
    assert sent["subject"] == "Re: Admission fees"


def test_email_draft_latest_declining(v208):
    client, *_ = v208
    r = cmd(client, "draft a reply to the latest email declining")
    assert r["needs_confirmation"] and r["data"]["to"] == "ahmed@example.com"


def test_email_draft_unknown_sender_honest(v208):
    client, *_ = v208
    # Contact exists but no inbox mail: still drafts to contact address.
    r = cmd(client, "reply to Ahmed's email agreeing")
    assert r["needs_confirmation"]
    r = cmd(client, "draft a reply to Zebra's email saying hi")
    assert r["success"] is False and "Recent senders" in r["reply"]


# --- 3. WhatsApp read + draft ----------------------------------------------

def test_whatsapp_read_opens_and_states_limits(v208, monkeypatch):
    client, opened, _d, _s, _t = v208

    async def fake_describe(question=""):
        return {"success": True, "reply": "Ahmed: admission open? (2 unread)"}
    monkeypatch.setattr(client.app.state.router.screen, "describe", fake_describe)
    r = cmd(client, "read my WhatsApp")
    assert r["action"] == "whatsapp_read" and r["success"] is True
    assert opened["url"] == "https://web.whatsapp.com"
    assert "no desktop API" in r["reply"] and "Ahmed" in r["reply"]


def test_whatsapp_read_unreadable_screen_honest(v208, monkeypatch):
    client, _o, _d, _s, _t = v208

    async def fake_describe(question=""):
        return {"success": False, "reason": "No OCR/vision."}
    monkeypatch.setattr(client.app.state.router.screen, "describe", fake_describe)
    r = cmd(client, "check my WhatsApp messages")
    assert r["success"] is False and "couldn't read" in r["reply"]


def test_whatsapp_draft_confirm_opens_prefilled_not_sent(v208):
    client, opened, _d, _s, _t = v208
    text = "draft a reply to Ahmed on WhatsApp saying admission is open"
    r = cmd(client, text)
    assert r["action"] == "whatsapp_draft" and r["needs_confirmation"]
    assert "never send" in r["reply"]
    r2 = cmd(client, text, confirm=True)
    assert r2["success"] is True
    assert opened["url"].startswith("https://wa.me/923451234567?text=")
    assert "press send" in r2["reply"] and "not sent" in r2["reply"]


def test_whatsapp_draft_unknown_contact(v208):
    client, *_ = v208
    r = cmd(client, "draft a reply to Zebra on WhatsApp saying hi")
    assert r["success"] is False and "Contacts" in r["reply"]


# --- 4. SEO + content --------------------------------------------------------

FIXTURE = """<!DOCTYPE html><html lang="en"><head>
<title>Digital Marketing Course in Lahore | Hajvery</title>
<meta name="description" content="Learn digital marketing in Lahore with practical projects, expert teachers and certificate. WhatsApp for admission details today.">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta property="og:title" content="Digital Marketing Course">
<link rel="canonical" href="https://hajverycollege.com/courses/digital-marketing">
</head><body><h1>Digital Marketing Course in Lahore</h1>
<h2>What you will learn</h2><p>""" + ("Practical SEO and ads training. " * 80) + """</p>
<h2>Admissions</h2><img src="a.jpg" alt="Students learning SEO">
<img src="b.jpg"><a href="/courses">Courses</a><a href="/contact">Contact</a>
<a href="/about">About</a><a href="https://google.com">Google</a>
</body></html>"""


def test_seo_audit_fixture():
    report = analyze_html(FIXTURE, "https://hajverycollege.com/x", 0.8, 200)
    assert report["score"] >= 80, report["issues"]
    names = {c["name"]: c["ok"] for c in report["checks"]}
    assert names["Title tag"] and names["Single H1"] and names["HTTPS"]
    assert not names["Image alt text"]  # one img lacks alt
    md = audit_markdown(report)
    assert "SEO Audit" in md and "Image alt text" in md


def test_seo_audit_bad_page_scores_low():
    report = analyze_html("<html><body><p>hi</p></body></html>",
                          "http://example.com", 5.0, 200)
    assert report["score"] < 40
    assert len(report["issues"]) >= 6


def test_seo_audit_command_saves_report(v208, monkeypatch):
    client, _o, _d, _s, tmp = v208
    import jarvis.commands as commands

    async def fake_audit(url):
        report = analyze_html(FIXTURE, "https://hajverycollege.com", 0.5, 200)
        report["success"] = True
        return report
    monkeypatch.setattr(commands, "fetch_and_audit", fake_audit)
    r = cmd(client, "SEO audit hajverycollege.com")
    assert r["action"] == "seo_audit" and r["success"] is True
    assert "out of 100" in r["reply"]
    saved = list((tmp / "JARVIS Content").glob("*.md"))
    assert saved and "SEO Audit" in saved[0].read_text(encoding="utf-8")


@pytest.mark.parametrize("text,kind", [
    ("write a blog post about digital marketing for my website", "blog"),
    ("write a social post about admissions open", "social"),
    ("keyword ideas for computer courses in Lahore", "keywords"),
    ("write an ad about spoken English course", "ad"),
    ("write a youtube script about SEO basics", "script"),
])
def test_content_commands_save_file(v208, text, kind):
    client, _o, _d, _s, tmp = v208
    r = cmd(client, text)
    assert r["action"] == "content" and r["success"] is True, r
    assert r["data"]["kind"] == kind
    assert list((tmp / "JARVIS Content").glob("*.md"))


def test_save_content_creates_folder(tmp_path):
    path = save_content("blog", "My Post!", "# Hello", base=tmp_path)
    assert path.exists() and "JARVIS Content" in str(path)


# --- lecture topics ---------------------------------------------------------

@pytest.mark.parametrize("topic", ["digital marketing", "SEO",
                                   "search engine optimization"])
def test_lecture_fallback_handles_marketing_topics(topic):
    lec = fallback_lecture(topic)
    assert topic in lec["hook"] and lec["sections"] and lec["quiz"]
