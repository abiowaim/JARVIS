"""v2.0.7: meeting/alarm phrasings, lecture model choice + structure."""
import asyncio
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from jarvis.agent import parse_alarm, parse_meeting  # noqa: E402
from jarvis.lecture import (fallback_lecture, generate_lecture,  # noqa: E402
                            lecture_markdown, pick_lecture_model)

NOW = datetime(2026, 12, 23, 10, 0, tzinfo=timezone.utc).astimezone()  # Wed


def test_meeting_phrasings():
    cases = [
        ("setup meeting with Ahmed tomorrow at 5pm about admissions", "ahmed", 24, 17, "admissions"),
        ("set up a meeting with Fatima at 5", "fatima", 23, 17, "Meeting"),
        ("schedule a meeting tomorrow 5 pm with Ahmed", "ahmed", 24, 17, "Meeting"),
        ("meeting with Ahmed next Monday at 17:00", "ahmed", 28, 17, "Meeting"),
        ("book meeting about fees friday 11am", "", 25, 11, "fees"),
        ("arrange meeting tomorrow about admissions", "", 24, 10, "admissions"),
        ("create meeting with Ali tomorrow at 5:30pm about fees", "ali", 24, 17, "fees"),
    ]
    for text, who, day, hour, topic in cases:
        p = parse_meeting(text, now=NOW)
        assert p and p["who"] == who and p["when"].day == day, (text, p)
        assert p["when"].hour == hour and p["topic"] == topic, (text, p)


def test_meeting_no_contact_still_parses():
    p = parse_meeting("setup meeting tomorrow at 5pm", now=NOW)
    assert p["who"] == "" and p["when"].hour == 17


def test_alarm_phrasings():
    cases = [("set alarm for 7am", 24, 7), ("set an alarm tomorrow 5 pm", 24, 17),
             ("wake me at 6", 24, 6), ("set alarm for 17:00", 23, 17),
             ("set alarm tomorrow at five pm", 24, 17),
             ("set alarm for 7:30 am tomorrow", 24, 7)]
    for text, day, hour in cases:
        p = parse_alarm(text, now=NOW)
        assert p and p["when"].day == day and p["when"].hour == hour, (text, p)
    p = parse_alarm("alarm in 10 minutes", now=NOW)
    assert (p["when"] - NOW).total_seconds() == 600


def test_lecture_model_prefers_quality():
    assert pick_lecture_model(["qwen2.5:3b-instruct", "qwen3.5:4b"]) == "qwen3.5:4b"
    assert pick_lecture_model(["qwen2.5:1.5b-instruct"], "qwen2.5:1.5b-instruct") \
        == "qwen2.5:1.5b-instruct"


def test_fallback_lecture_professional_structure():
    lec = fallback_lecture("digital marketing")
    assert lec["hook"] and lec["prerequisites"] and lec["homework"]
    for s in lec["sections"]:
        assert s["definition"] and s["example"] and s["mistake"] and s["check"]
    assert all(isinstance(q, dict) and q["a"] for q in lec["quiz"])
    md = lecture_markdown(lec)
    assert "Teacher script" in md and "Answer:" in md and "Homework" in md


class _FakeOllama:
    def __init__(self):
        self.calls = []

    async def status(self):
        return {"available": True, "models": ["qwen2.5:3b-instruct", "qwen3.5:4b"],
                "current_model": "qwen2.5:3b-instruct", "model_present": True}

    async def chat(self, messages, model=None, **gen):
        self.calls.append((model, gen))
        import json
        sections = [{"heading": f"S{i}", "definition": "d", "points": ["p"],
                     "example": "e", "mistake": "m", "check": "c?",
                     "code": "", "flow": ["A", "B"], "spoken": "script"}
                    for i in range(5)]
        return {"success": True, "reply": json.dumps({
            "hook": "h", "objectives": ["Define x"], "prerequisites": ["none"],
            "sections": sections, "summary": "sum",
            "quiz": [{"q": "q1", "a": "a1"}], "homework": "hw"})}


def test_generate_lecture_uses_quality_model_and_big_budget():
    fake = _FakeOllama()
    lec = asyncio.run(generate_lecture(fake, "SEO", "beginner"))
    assert lec["ai_generated"] and lec["model_used"] == "qwen3.5:4b"
    model, gen = fake.calls[0]
    assert model == "qwen3.5:4b" and gen["num_predict"] >= 2000
    assert len(lec["sections"]) == 5 and lec["quiz"][0]["a"] == "a1"
