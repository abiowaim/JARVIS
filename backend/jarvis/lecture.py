"""Teacher / Lecture Mode (v2.0.6): structured lecture generation,
notes saved to Documents, lecture history in memory."""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path


def fallback_lecture(topic: str, level: str = "beginner") -> dict:
    return {
        "topic": topic, "level": level,
        "objectives": [f"Understand what {topic} is and why it matters",
                       f"Learn the key concepts of {topic}",
                       f"See real-life examples of {topic}"],
        "sections": [
            {"heading": "Introduction",
             "points": [f"Today we learn about {topic}.",
                        "By the end, you will be able to explain it in your own words."],
             "spoken": f"Assalam o alaikum students. Today our topic is {topic}. "
                       "Listen carefully, and ask questions at the end of each part."},
            {"heading": "Key concepts",
             "points": ["Main idea", "Important terms", "How it works"],
             "spoken": f"Let us understand the main idea of {topic} step by step, "
                       "with simple examples from daily life."},
            {"heading": "Real-life examples",
             "points": ["Example from daily life", "Example from a job or business"],
             "spoken": "Now some real-life examples, so you can see where this is used."},
        ],
        "summary": f"Today we covered the basics of {topic}, its key concepts, and real examples.",
        "quiz": [f"What is {topic} in your own words?",
                 f"Give one real-life example of {topic}.",
                 f"Why is {topic} important?"],
    }


async def generate_lecture(ollama, topic: str, level: str = "beginner",
                           language: str = "english", course: str = "") -> dict:
    status = await ollama.status()
    if not (status["available"] and status.get("model_present")):
        return {**fallback_lecture(topic, level), "ai_generated": False}
    lang_note = ("Mix simple English with occasional Urdu words to help students."
                 if language == "urdu-mix" else "Use simple, clear spoken English.")
    prompt = (
        f"Create a lecture for {level} students"
        + (f" of {course}" if course else "")
        + f" on the topic: {topic}. {lang_note} "
        "Reply with ONLY valid JSON, no markdown, in this shape: "
        '{"objectives": ["...","...","..."], '
        '"sections": [{"heading": "...", "points": ["short board point", "..."], '
        '"spoken": "2-4 sentences the teacher says aloud, simple words, one real-life example"}], '
        '"summary": "...", "quiz": ["question 1", "question 2", "question 3"]} '
        "Use 4-6 sections. Board points must be very short (max 8 words).")
    result = await ollama.chat([
        {"role": "system", "content": "You are an expert teacher creating structured lectures. Output only JSON."},
        {"role": "user", "content": prompt}])
    if result["success"] and result["reply"]:
        text = re.sub(r"^```(?:json)?|```$", "", result["reply"].strip(), flags=re.M).strip()
        try:
            data = json.loads(text[text.index("{"):text.rindex("}") + 1])
            if data.get("sections"):
                return {"topic": topic, "level": level, "ai_generated": True,
                        "objectives": data.get("objectives") or [],
                        "sections": data["sections"],
                        "summary": data.get("summary") or "",
                        "quiz": data.get("quiz") or []}
        except Exception:  # noqa: BLE001 - fallback below
            pass
    return {**fallback_lecture(topic, level), "ai_generated": False}


def lecture_markdown(lecture: dict) -> str:
    lines = [f"# Lecture: {lecture['topic']}",
             f"Level: {lecture.get('level', 'beginner')} · "
             f"{datetime.now().strftime('%d %B %Y')}", "",
             "## Learning objectives"]
    lines += [f"- {o}" for o in lecture.get("objectives") or []]
    for section in lecture.get("sections") or []:
        lines += ["", f"## {section.get('heading', '')}"]
        lines += [f"- {p}" for p in section.get("points") or []]
        if section.get("spoken"):
            lines += ["", section["spoken"]]
    lines += ["", "## Summary", lecture.get("summary") or "", "", "## Quiz"]
    lines += [f"{i}. {q}" for i, q in enumerate(lecture.get("quiz") or [], 1)]
    return "\n".join(lines) + "\n"


def save_lecture_notes(lecture: dict, documents_dir: Path | None = None) -> Path:
    base = documents_dir or (Path.home() / "Documents" / "JARVIS Lectures")
    base.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9 _-]", "", lecture["topic"]).strip() or "Lecture"
    path = base / f"{safe} - {datetime.now().strftime('%Y-%m-%d')}.md"
    path.write_text(lecture_markdown(lecture), encoding="utf-8")
    return path
