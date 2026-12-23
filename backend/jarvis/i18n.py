"""Urdu / Roman Urdu / English language layer (v2.1.0).

User asked: JARVIS speaks Urdu, understands Urdu + Roman Urdu commands,
and stops yapping (concise). Language modes:
  en   English replies
  ur   Urdu-script replies (Piper ur_PK voice reads these properly)
  mix  Roman Urdu replies with English terms (his teaching style) — default
"""
from __future__ import annotations

import re

LANGUAGES = ("en", "ur", "mix")


def reply_language(config: dict | None) -> str:
    cfg = config or {}
    lang = str((cfg.get("general") or {}).get("language")
               or (cfg.get("voice") or {}).get("reply_language")
               or "mix").strip().lower()
    aliases = {"english": "en", "urdu": "ur", "roman": "mix",
               "roman urdu": "mix", "urdu-mix": "mix", "auto": "mix"}
    lang = aliases.get(lang, lang)
    return lang if lang in LANGUAGES else "mix"


def reply_length(config: dict | None) -> str:
    val = str(((config or {}).get("general") or {}).get("reply_length")
              or "concise").strip().lower()
    return val if val in ("concise", "normal", "detailed") else "concise"


def execution_mode(config: dict | None) -> bool:
    return bool(((config or {}).get("general") or {}).get("execution_mode", True))


_STRINGS = {
    "done": {"en": "Done, {sir}.", "mix": "Ho gaya, {sir}.",
             "ur": "ہو گیا، {sir}۔"},
    "always": {"en": "Always, {sir}.", "mix": "Hamesha hazir, {sir}.",
               "ur": "ہمیشہ حاضر، {sir}۔"},
    "greeting": {"en": "Good day, {sir}.", "mix": "Assalam-o-Alaikum, {sir}.",
                 "ur": "السلام علیکم، {sir}۔"},
    "not_caught": {"en": "I didn't catch that, {sir}.",
                   "mix": "Samajh nahi aaya, {sir}. Dobara bol dein.",
                   "ur": "سمجھ نہیں آیا، {sir}۔ دوبارہ بول دیں۔"},
    "desktop_off": {
        "en": "Desktop control is off, {sir}. Settings, Privacy, Full control ON karein.",
        "mix": "Desktop control off hai, {sir}. Settings, Privacy, Full control ON karein.",
        "ur": "ڈیسک ٹاپ کنٹرول بند ہے، {sir}۔ سیٹنگز، پرائیویسی، فل کنٹرول آن کریں۔"},
    "confirm_send": {
        "en": "Message typed, {sir}. Send karun?",
        "mix": "Message likh diya, {sir}. Send karun?",
        "ur": "پیغام لکھ دیا، {sir}۔ بھیج دوں؟"},
    "sent": {"en": "Sent, {sir}.", "mix": "Bhej diya, {sir}.",
             "ur": "بھیج دیا، {sir}۔"},
    "stopped": {"en": "Stopped, {sir}.", "mix": "Rok diya, {sir}.",
                "ur": "روک دیا، {sir}۔"},
    "no_task": {"en": "No task running, {sir}.",
                "mix": "Koi task nahi chal raha, {sir}.",
                "ur": "کوئی کام نہیں چل رہا، {sir}۔"},
    "executing": {"en": "On it, {sir}.", "mix": "Kar raha hoon, {sir}.",
                  "ur": "کر رہا ہوں، {sir}۔"},
    "not_found_screen": {
        "en": "'{target}' screen par nahi mila, {sir}.",
        "mix": "'{target}' screen par nahi mila, {sir}.",
        "ur": "'{target}' اسکرین پر نہیں ملا، {sir}۔"},
    "screenshot_saved": {
        "en": "Screenshot saved, {sir}: {path}",
        "mix": "Screenshot save ho gaya, {sir}: {path}",
        "ur": "اسکرین شاٹ محفوظ ہو گیا، {sir}: {path}"},
    "clipboard_empty": {
        "en": "Clipboard empty hai, {sir}.",
        "mix": "Clipboard khali hai, {sir}.",
        "ur": "کلپ بورڈ خالی ہے، {sir}۔"},
    "language_set": {
        "en": "Language: English, {sir}.",
        "mix": "Theek hai {sir}, ab Roman Urdu mein baat karunga.",
        "ur": "ٹھیک ہے {sir}، اب اردو میں بات کروں گا۔"},
    "execution_on": {
        "en": "Execution Mode ON, {sir}. Task dein, cursor se kar dunga.",
        "mix": "Execution Mode ON, {sir}. Task dein, cursor se kar dunga.",
        "ur": "ایگزیکیوشن موڈ آن، {sir}۔ کام دیں، کرسر سے کر دوں گا۔"},
    "execution_off": {
        "en": "Execution Mode OFF, {sir}.",
        "mix": "Execution Mode OFF, {sir}.",
        "ur": "ایگزیکیوشن موڈ آف، {sir}۔"},
    "concise_on": {
        "en": "Short replies ON, {sir}.",
        "mix": "Theek hai {sir}, ab short jawab dunga.",
        "ur": "ٹھیک ہے {sir}، اب مختصر جواب دوں گا۔"},
    "help_short": {
        "en": ("mouse/screen control, Execution Mode cursor tasks, WhatsApp, "
               "email/Gmail, WhatsApp call, Lecture, chess, meeting, alarm, "
               "content, crimson mode, mini logo — all of it, {sir}. "
               "Confidential things I ask first."),
        "mix": ("mouse/screen control, Execution Mode cursor tasks, WhatsApp, "
                "email/Gmail, WhatsApp call, Lecture, chess, meeting, alarm, "
                "SEO audit, blog post, tasveer banao (free local), crimson mode, "
                "mini logo — sab kar sakta hoon, {sir}. "
                "Confidential cheez pehle poochunga."),
        "ur": ("ماؤس، اسکرین، ایپس، واٹس ایپ، ای میل، لیکچر، شطرنج، میٹنگ، "
               "الارم، ایس ای او، مواد — سب کر سکتا ہوں، {sir}۔ "
               "خفیہ چیز پہلے پوچھوں گا۔")},
}


def t(config: dict | None, key: str, sir: str = "Sir", **kw) -> str:
    lang = reply_language(config)
    entry = _STRINGS.get(key, {})
    text = entry.get(lang) or entry.get("mix") or entry.get("en") or key
    return text.format(sir=sir, **kw)


def language_prompt(config: dict | None, detail: bool = False) -> str:
    """Strict language + anti-yapper instructions appended to system prompt."""
    lang = reply_language(config)
    length = "detailed" if detail else reply_length(config)
    if lang == "ur":
        lang_rule = ("Reply ONLY in Urdu script (اردو), simple and clear. "
                     "Keep technical terms (WhatsApp, SEO, Chrome) in English.")
    elif lang == "mix":
        lang_rule = ("Reply in Roman Urdu mixed with English terms, like a "
                     "Pakistani teacher speaks (e.g. 'Ho gaya Sir, WhatsApp "
                     "khol diya hai'). Never Urdu script, never Hindi.")
    else:
        lang_rule = "Reply in English."
    if length == "concise":
        len_rule = ("CONCISE MODE: maximum 1-2 short sentences. No preamble, "
                    "no repetition, no lists unless asked. Action done = one "
                    "short line. Detail only when user asks 'detail mein batao'.")
    elif length == "detailed":
        len_rule = "User asked for detail: explain properly, structured."
    else:
        len_rule = "Keep replies short: 2-3 sentences maximum."
    return f"{lang_rule} {len_rule}"


def concise_reply(text: str, config: dict | None, detail: bool = False,
                  max_sentences: int = 2) -> str:
    """Hard cap for chat replies in concise mode (lecture/drafts exempt —
    callers only apply this to plain conversation)."""
    text = (text or "").strip()
    if detail or reply_length(config) != "concise" or not text:
        return text
    parts = re.split(r"(?<=[.!?؟۔])\s+", text)
    if len(parts) > max_sentences:
        text = " ".join(parts[:max_sentences]).strip()
    return text[:420].rstrip()


# ---------------------------------------------------------------------------
# Roman Urdu / Urdu-script command normalisation -> canonical English command
# the existing router already understands. Body text (message content etc.)
# is preserved untouched.
# ---------------------------------------------------------------------------

_URDU_SCRIPT = [
    ("واٹس ایپ پڑھو", "read my whatsapp"),
    ("ای میل پڑھو", "read my emails"),
    ("ماؤس گھماؤ", "move my mouse"),
    ("اسکرین پر کیا ہے", "what's on my screen"),
    ("الارم لگاؤ", "set alarm"),
    ("میٹنگ لگاؤ", "setup meeting"),
    ("بند کرو", "close"),
    ("کھولو", "open"),
    ("چلاؤ", "play"),
    ("بتاؤ", "tell me"),
]


def normalize_urdu_command(raw: str) -> str | None:
    """Return canonical command if input is Urdu/Roman Urdu, else None."""
    text = (raw or "").strip()
    if not text:
        return None
    low = re.sub(r"^(jarvis|hey jarvis|ok jarvis)[,\s]+", "",
                 text.lower()).strip(" .!?")

    for ur, en in _URDU_SCRIPT:
        if ur in text:
            rest = text.replace(ur, "").strip(" ،۔")
            return (en + (" " + rest if rest else "")).strip()

    # --- mode / language / length toggles ---
    if re.search(r"\b(urdu|roman urdu) (mein|me) (baat|bolo|jawab)", low) or \
            low in ("urdu mein baat karo", "roman urdu mein baat karo"):
        return "set language mix"
    if re.search(r"\b(urdu script|khalis urdu|asli urdu)\b", low):
        return "set language ur"
    if re.search(r"\b(english|angrezi) (mein|me) (baat|bolo|jawab)", low):
        return "set language en"
    if re.search(r"execution mode (on|chalao|lagao)", low) or \
            low in ("execution mode", "cursor se karo", "khud karo"):
        return "execution mode on"
    if re.search(r"execution mode (off|band)", low):
        return "execution mode off"
    if re.search(r"(short|chota|mukhtasar) (jawab|reply|bolo)", low) or \
            "zyada mat bolo" in low or "kam bolo" in low:
        return "set reply length concise"
    m = re.match(r"(?:detail mein batao|tafseel se batao|detail batao)[:\s]+(.+)", low)
    if m:
        return "detail: " + m.group(1)

    # --- WhatsApp call / Gmail / image / write anywhere ---
    m = re.match(r"(.+?) ko whatsapp (video )?call karo$", text, re.I)
    if m:
        kind = "video " if m.group(2) else ""
        return f"whatsapp {kind}call {m.group(1).strip()}"
    if re.match(r"(meri )?gmail (check karo|parho|dikhao)$", low) or \
            low in ("gmail check karo", "meri emails parho"):
        return "read my emails"
    if re.match(r"gmail (kholo|par jao|mein jao)( cursor se| mouse se)?$", low):
        return "go to gmail by cursor"
    m = re.match(r"(?:tasveer|image|photo|picture) banao[:\s]+(.+)", text, re.I)
    if m:
        return f"generate image {m.group(1).strip()}"
    m = re.match(r"(?:is tasveer|tasveer|image) ko edit karo[:\s]+(.+)", text, re.I)
    if m:
        return f"edit image {m.group(1).strip()}"
    if re.match(r"(video banao|video generate karo)", low):
        return "generate video"
    if low in ("image model download karo", "tasveer model download karo"):
        return "download image model"
    m = re.match(r"yeh likho[:\s]+(.+)", text, re.I)
    if m:
        return f"type {m.group(1).strip()}"
    if re.match(r"screen watch (on|chalao)$", low):
        return "screen watch on"
    if re.match(r"screen watch (off|band karo)$", low):
        return "screen watch off"

    # --- WhatsApp message: "Ahmed ko WhatsApp par message likho ke ..." ---
    m = re.match(r"(.+?) ko whatsapp (?:par|pe|per) (?:message )?"
                 r"(?:likho|bhejo|karo|message karo)(?: ke| ki| :)?\s+(.+)",
                 text, re.I)
    if m:
        return f"message {m.group(1).strip()} on whatsapp saying {m.group(2).strip()}"
    m = re.match(r"whatsapp (?:par|pe) (.+?) ko (?:message )?"
                 r"(?:likho|bhejo)(?: ke)?\s+(.+)", text, re.I)
    if m:
        return f"message {m.group(1).strip()} on whatsapp saying {m.group(2).strip()}"
    if re.match(r"whatsapp (parho|check karo|dikhao|kholo aur parho)$", low) or \
            low in ("whatsapp parho", "mere whatsapp messages parho"):
        return "read my whatsapp"
    if re.match(r"(email|mail) (parho|check karo|dikhao)$", low):
        return "read my emails"

    # --- browser search + first result ---
    m = re.match(r"(?:chrome|browser) (?:mein|me) (.+?) search karo"
                 r"(?: aur (?:pehla|first) result kholo)?$", text, re.I)
    if m:
        suffix = " and open first result" if "result" in low else ""
        return f"browser search {m.group(1).strip()}{suffix}"
    m = re.match(r"(.+?) search karo(?: aur (?:pehla|first) result kholo)?$",
                 text, re.I)
    if m and "youtube" not in low:
        suffix = " and open first result" if "result" in low else ""
        return f"browser search {m.group(1).strip()}{suffix}"

    # --- YouTube play ---
    m = re.match(r"youtube (?:par|pe) (.+?) (?:chalao|lagao|play karo)$", text, re.I)
    if m:
        return f"play {m.group(1).strip()} on youtube"
    m = re.match(r"(.+?) (?:chalao|lagao)(?: youtube (?:par|pe))?$", text, re.I)
    if m and re.search(r"\b(video|song|gana|lecture|naat|tilawat)\b", low):
        return f"play {m.group(1).strip()} on youtube"

    # --- notepad / word dictation ---
    m = re.match(r"(notepad|word) (?:mein|me) (?:likho|type karo)[:\s]+(.+)",
                 text, re.I)
    if m:
        return f"type in {m.group(1).lower()}: {m.group(2).strip()}"

    # --- open / close apps & sites: "chrome kholo", "youtube kholo" ---
    m = re.match(r"(.+?) (kholo|khol do|kholain|open karo)$", low)
    if m and not re.search(r"\b(result|file|folder)\b", low):
        return f"open {m.group(1).strip()}"
    m = re.match(r"(kholo|open karo) (.+)$", low)
    if m:
        return f"open {m.group(2).strip()}"
    m = re.match(r"(.+?) (band karo|band kar do|close karo)$", low)
    if m:
        return f"close {m.group(1).strip()}"

    # --- file / folder ---
    m = re.match(r"(.+?) (?:file|folder) kholo$", low)
    if m:
        return f"open file {m.group(1).strip()}"
    m = re.match(r"(documents|downloads|desktop|pictures) (?:folder )?kholo$", low)
    if m:
        return f"open file {m.group(1)}"

    # --- mouse / scroll / type / click ---
    if re.match(r"(mouse|cursor) (ghumao|hilao|move karo|chalao)$", low):
        return "move my mouse"
    if re.match(r"(neeche|niche) scroll karo$|scroll (karo|neeche karo)$", low):
        return "scroll down"
    if re.match(r"(upar|oopar) scroll karo$", low):
        return "scroll up"
    m = re.match(r"(.+?) (?:par|pe) click karo$", text, re.I)
    if m:
        return f"click {m.group(1).strip()}"
    m = re.match(r"(?:likho|type karo)[:\s]+(.+)", text, re.I)
    if m:
        return f"type {m.group(1).strip()}"

    # --- alarm / meeting / reminder ---
    m = re.match(r"(?:kal |aaj )?(?:subah |shaam |raat )?(\d{1,2})(?::(\d{2}))?"
                 r"\s*(?:baje|am|pm)?\s*(?:ka )?alarm lagao$", low)
    if m:
        day = "tomorrow " if low.startswith("kal") else ""
        ampm = "pm" if "shaam" in low or "raat" in low else "am"
        mins = f":{m.group(2)}" if m.group(2) else ""
        return f"set alarm {day}for {m.group(1)}{mins}{ampm}"
    m = re.match(r"alarm lagao (?:kal )?(?:subah |shaam )?(\d{1,2})"
                 r"(?::(\d{2}))?\s*(?:baje|am|pm)?$", low)
    if m:
        day = "tomorrow " if "kal" in low else ""
        ampm = "pm" if "shaam" in low else "am"
        mins = f":{m.group(2)}" if m.group(2) else ""
        return f"set alarm {day}for {m.group(1)}{mins}{ampm}"
    m = re.match(r"(.+?) (?:ke saath|ke sath|se) meeting lagao"
                 r"(?: kal)?(?: (\d{1,2})(?::(\d{2}))? ?(?:baje|am|pm)?)?"
                 r"(?: (.+?) (?:ke baare mein|par|about))?$", text, re.I)
    if m:
        when = "tomorrow " if "kal" in low else ""
        hour = f"at {m.group(2)}pm " if m.group(2) else ""
        topic = f"about {m.group(4).strip()}" if m.group(4) else ""
        return f"setup meeting with {m.group(1).strip()} {when}{hour}{topic}".strip()
    if low.startswith("meeting lagao"):
        return "setup meeting " + text[len("meeting lagao"):].strip()

    # --- screen / screenshot / clipboard / volume / window ---
    if re.search(r"(yeh|ye) kya hai screen (par|pe)", low) or \
            low in ("screen par kya hai", "screen dikhao", "screen parho"):
        return "what's on my screen"
    if re.match(r"screenshot (lo|le lo|banao)$", low):
        return "take screenshot"
    if re.match(r"(copy karo|copy kar lo)$", low):
        return "copy selected"
    if re.match(r"(paste karo|paste kar do)$", low):
        return "paste"
    if re.match(r"clipboard (parho|batao|dikhao)$", low):
        return "read clipboard"
    if re.search(r"volume (barhao|zyada karo|upar karo)", low) or \
            low == "awaz barhao":
        return "volume up"
    if re.search(r"volume (kam karo|neeche karo)", low) or low == "awaz kam karo":
        return "volume down"
    if re.search(r"(awaz|volume) band karo", low):
        return "mute"
    if re.match(r"window (choti|minimize) karo$", low):
        return "minimize window"
    if re.match(r"window (bari|badi|maximize|full) karo$", low):
        return "maximize window"
    if re.match(r"window (left|bayein) (lagao|karo)$", low):
        return "snap window left"
    if re.match(r"window (right|dayein) (lagao|karo)$", low):
        return "snap window right"
    if re.match(r"(lecture|class) (shuru karo|start karo) (.+)", low):
        topic = re.sub(r"^(lecture|class) (shuru karo|start karo)\s+", "", low)
        return f"explain {topic} to my students"
    m = re.match(r"(.+?) (samjhao|parhao)(?: students ko| class ko)?$", low)
    if m and len(m.group(1).split()) <= 6:
        return f"explain {m.group(1).strip()} to my students"
    if low in ("ruk jao", "rukjao", "band karo task", "task roko"):
        return "stop task"
    if low in ("shukriya", "bohat shukriya", "thanks", "thank you"):
        return "thanks"
    if low in ("assalam o alaikum", "assalamualaikum", "salam"):
        return "hello"
    return None
