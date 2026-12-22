"""Teacher / Lecture Mode: professor-grade structured lecture generation.

v2.0.7: lecture prep uses the best installed model (quality over speed —
it is a one-time preparation step), a much richer prompt, and a large
generation budget. (v2.0.6 silently capped generation at 120 tokens via
the conversational payload, so lectures were truncated/shallow or fell
back to the template.)"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

# Best-first for lecture preparation quality.
LECTURE_MODEL_PREFERENCE = ["qwen3.5:4b", "qwen2.5:7b-instruct", "llama3.1:8b",
                            "qwen2.5:3b-instruct", "llama3.2:3b",
                            "qwen2.5:1.5b-instruct"]


def pick_lecture_model(installed: list[str], current: str = "") -> str:
    for model in LECTURE_MODEL_PREFERENCE:
        if model in installed:
            return model
    return current or (installed[0] if installed else "")


def fallback_lecture(topic: str, level: str = "beginner") -> dict:
    return {
        "topic": topic, "level": level, "ai_generated": False,
        "hook": f"Students, today we master {topic} — a skill you will use in real work.",
        "objectives": [f"Define {topic} in your own words",
                       f"Explain how {topic} works, step by step",
                       f"Apply {topic} to a real-life example",
                       "Avoid the common mistakes beginners make"],
        "prerequisites": ["Basic computer use", "Notebook and pen for key points"],
        "sections": [
            {"heading": "Introduction",
             "definition": f"{topic}: what it is and why it matters.",
             "points": [f"Today we learn {topic}.", "Why employers value this skill",
                        "What you will be able to do by the end"],
             "example": "Think of a shop in Lahore that wants more customers — "
                        "skills like this are how it grows.",
             "mistake": "Trying to memorise definitions without practising.",
             "check": f"In one line, what is {topic}?",
             "spoken": f"Assalam o alaikum students. Today our topic is {topic}. "
                       "By the end of this lecture you will explain it in your own "
                       "words and use it in a practical example. Note the objectives "
                       "on the board."},
            {"heading": "Key concepts",
             "definition": "The main building blocks, one at a time.",
             "points": ["Main idea first", "Important terms defined simply",
                        "How the parts connect"],
             "example": "We will take one small example and walk through it slowly.",
             "mistake": "Skipping the basics and jumping to advanced steps.",
             "check": "Which key term was new for you today?",
             "spoken": f"Now the key concepts of {topic}, step by step. Do not worry "
                       "about memorising; understand the logic and the terms will stay."},
            {"heading": "Worked example",
             "definition": "Applying the concepts to a realistic task.",
             "points": ["Step 1: understand the goal", "Step 2: apply the method",
                        "Step 3: check the result"],
             "example": "A complete worked example from a real job or business.",
             "mistake": "Copying steps without checking why each step is done.",
             "check": "What was the first step, and why?",
             "spoken": "Now watch carefully: a complete worked example. I will explain "
                       "the reason behind every step, not only the step itself."},
            {"heading": "Common mistakes & best practice",
             "definition": "What beginners get wrong, and the professional way.",
             "points": ["Mistake 1 and its fix", "Mistake 2 and its fix",
                        "Professional checklist"],
             "example": "Two students, same task — one careful, one rushed.",
             "mistake": "Rushing to finish instead of verifying the result.",
             "check": "Name one mistake you will avoid from today.",
             "spoken": "Finally, the mistakes I see every batch, and how professionals "
                       "avoid them. Write this checklist in your notebooks."},
        ],
        "summary": f"Today we covered what {topic} is, its key concepts, a worked "
                   "example, and the common mistakes to avoid.",
        "quiz": [{"q": f"What is {topic} in your own words?",
                  "a": "A clear one-line definition using the key terms from the board."},
                 {"q": f"Give one real-life example of {topic}.",
                  "a": "Any correct example connecting the concept to daily life or work."},
                 {"q": f"What is one common mistake in {topic}, and how do you avoid it?",
                  "a": "Name a mistake from the checklist and its fix."}],
        "homework": f"Write five lines explaining {topic} to a friend, with one example.",
    }


def _normalise_quiz(raw) -> list[dict]:
    out = []
    for item in raw or []:
        if isinstance(item, dict):
            q = str(item.get("q") or item.get("question") or "").strip()
            a = str(item.get("a") or item.get("answer") or "").strip()
        else:
            q, a = str(item).strip(), ""
        if q:
            out.append({"q": q, "a": a})
    return out[:5]


def _normalise_sections(raw) -> list[dict]:
    sections = []
    for s in raw or []:
        if not isinstance(s, dict) or not s.get("heading"):
            continue
        sections.append({
            "heading": str(s["heading"]).strip(),
            "definition": str(s.get("definition") or "").strip(),
            "points": [str(p).strip() for p in (s.get("points") or []) if str(p).strip()][:6],
            "example": str(s.get("example") or "").strip(),
            "mistake": str(s.get("mistake") or s.get("common_mistake") or "").strip(),
            "check": str(s.get("check") or s.get("check_question") or "").strip(),
            "code": str(s.get("code") or "").strip(),
            "flow": [str(f).strip() for f in (s.get("flow") or []) if str(f).strip()][:5],
            "spoken": str(s.get("spoken") or "").strip(),
        })
    return sections


async def generate_lecture(ollama, topic: str, level: str = "beginner",
                           language: str = "english", course: str = "") -> dict:
    status = await ollama.status()
    if not status["available"] or not status.get("models"):
        lec = fallback_lecture(topic, level)
        lec["note"] = ("AI engine offline, Sir — this is the built-in template "
                       "lecture. Start Ollama for a full professor-grade lecture.")
        return lec
    model = pick_lecture_model(status.get("models") or [],
                               status.get("current_model") or "")
    lang_note = ("Speak simple English and naturally mix a few Urdu words "
                 "(e.g. 'samajh aya?', 'note kar lein') to help Pakistani students."
                 if language == "urdu-mix" else
                 "Use simple, clear spoken English suitable for Pakistani students "
                 "whose first language is Urdu/Punjabi.")
    prompt = f"""You are a senior professor at a skills institute in Lahore preparing a complete classroom lecture.

Topic: {topic}
Level: {level} students{(' · Course: ' + course) if course else ''}
{lang_note}

Write a PROFESSIONAL, classroom-ready lecture. Depth matters: real definitions, correct facts, concrete Pakistani real-life/business examples, worked steps. No filler, no repetition.

Reply with ONLY valid JSON (no markdown fences) in exactly this shape:
{{
 "hook": "2 spoken sentences that grab attention with a real-life situation",
 "objectives": ["4 measurable objectives starting with verbs: Define/Explain/Apply/Compare"],
 "prerequisites": ["2-3 things students should already know"],
 "sections": [
   {{"heading": "short section title",
     "definition": "one precise definition sentence for the board",
     "points": ["board point max 9 words", "4-6 points"],
     "example": "one concrete real-life example with names/numbers",
     "mistake": "one common student mistake and its fix",
     "check": "one quick question to ask the class",
     "code": "ONLY for programming topics: short code snippet, else empty string",
     "flow": ["Step 1 label", "Step 2 label", "Step 3 label"],
     "spoken": "6-10 sentences the teacher actually says aloud: greeting/transition, explanation, example walkthrough, emphasis ('note this point'), closing check. Natural spoken style."}}
 ],
 "summary": "4-5 sentence spoken recap of the whole lecture",
 "quiz": [{{"q": "question", "a": "model answer"}}, {{"q": "...", "a": "..."}}, {{"q": "...", "a": "..."}}],
 "homework": "one practical homework task"
}}
Use 5-6 sections progressing: introduction -> core concepts -> how it works -> worked example -> mistakes/best practice -> applications/career value. Facts must be accurate; if unsure of a statistic, do not invent one."""
    result = await ollama.chat(
        [{"role": "system", "content":
          "You are a senior professor and curriculum designer. Output only valid JSON."},
         {"role": "user", "content": prompt}],
        model=model, num_predict=2800, num_ctx=8192, temperature=0.55)
    if result["success"] and result["reply"]:
        text = re.sub(r"^```(?:json)?|```$", "", result["reply"].strip(), flags=re.M).strip()
        try:
            data = json.loads(text[text.index("{"):text.rindex("}") + 1])
            sections = _normalise_sections(data.get("sections"))
            if len(sections) >= 3:
                return {"topic": topic, "level": level, "ai_generated": True,
                        "model_used": model,
                        "hook": str(data.get("hook") or "").strip(),
                        "objectives": [str(o) for o in data.get("objectives") or []],
                        "prerequisites": [str(p) for p in data.get("prerequisites") or []],
                        "sections": sections,
                        "summary": str(data.get("summary") or "").strip(),
                        "quiz": _normalise_quiz(data.get("quiz")),
                        "homework": str(data.get("homework") or "").strip()}
        except Exception:  # noqa: BLE001 - fallback below
            pass
    lec = fallback_lecture(topic, level)
    lec["note"] = ("The AI reply could not be read as a lecture, Sir — showing the "
                   "built-in template. Try again, or check Settings, AI.")
    lec["model_used"] = model
    return lec


def lecture_markdown(lecture: dict) -> str:
    lines = [f"# Lecture: {lecture['topic']}",
             f"Level: {lecture.get('level', 'beginner')} · "
             f"{datetime.now().strftime('%d %B %Y')}", ""]
    if lecture.get("hook"):
        lines += ["## Opening hook", lecture["hook"], ""]
    lines += ["## Learning objectives"]
    lines += [f"- {o}" for o in lecture.get("objectives") or []]
    if lecture.get("prerequisites"):
        lines += ["", "## Prerequisites"]
        lines += [f"- {p}" for p in lecture["prerequisites"]]
    for i, section in enumerate(lecture.get("sections") or [], 1):
        lines += ["", f"## {i}. {section.get('heading', '')}"]
        if section.get("definition"):
            lines += [f"> **Definition:** {section['definition']}", ""]
        lines += [f"- {p}" for p in section.get("points") or []]
        if section.get("flow"):
            lines += ["", "**Flow:** " + " → ".join(section["flow"])]
        if section.get("code"):
            lines += ["", "```", section["code"], "```"]
        if section.get("example"):
            lines += ["", f"**Example:** {section['example']}"]
        if section.get("mistake"):
            lines += ["", f"**Common mistake:** {section['mistake']}"]
        if section.get("check"):
            lines += ["", f"**Check understanding:** {section['check']}"]
        if section.get("spoken"):
            lines += ["", "### Teacher script", section["spoken"]]
    lines += ["", "## Summary", lecture.get("summary") or "", "", "## Quiz"]
    for i, item in enumerate(lecture.get("quiz") or [], 1):
        if isinstance(item, dict):
            lines.append(f"{i}. {item.get('q', '')}")
            if item.get("a"):
                lines.append(f"   - *Answer: {item['a']}*")
        else:
            lines.append(f"{i}. {item}")
    if lecture.get("homework"):
        lines += ["", "## Homework", lecture["homework"]]
    return "\n".join(lines) + "\n"


def save_lecture_notes(lecture: dict, documents_dir: Path | None = None) -> Path:
    base = documents_dir or (Path.home() / "Documents" / "JARVIS Lectures")
    base.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9 _-]", "", lecture["topic"]).strip() or "Lecture"
    path = base / f"{safe} - {datetime.now().strftime('%Y-%m-%d')}.md"
    path.write_text(lecture_markdown(lecture), encoding="utf-8")
    return path
