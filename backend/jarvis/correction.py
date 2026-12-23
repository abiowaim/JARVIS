"""Transcript auto-correction (v2.0.6): deterministic phonetic/fuzzy
command matching so misheard words still execute. LLM correction is a
second pass in the router for garbled text that matches nothing."""
from __future__ import annotations

import re

# Common whisper mishearings -> intended phrase (whole-word replacements).
MISHEARINGS = {
    "grown": "chrome", "crome": "chrome", "chrom": "chrome",
    "you tube": "youtube", "u tube": "youtube", "youtub": "youtube",
    "what's app": "whatsapp", "whats app": "whatsapp", "whatsap": "whatsapp",
    "chess dot com": "chess.com", "chest.com": "chess.com", "chess com": "chess.com",
    "spot a fy": "spotify", "spotifyy": "spotify",
    "g mail": "gmail", "gee mail": "gmail",
    "face book": "facebook", "insta gram": "instagram",
    "visual studio code": "vscode", "vs code": "vscode",
    "whether": "weather", "wether": "weather",
    "remind her": "reminder", "remainder": "reminder",
    "volume of": "volume up", "volume of the": "volume up",
    "pause the song": "pause music", "stop the song": "stop music",
    "open the chrome": "open chrome", "open the youtube": "open youtube",
    "play against a chess board": "play chess against a bot",
    "play chess board": "play chess against a bot",
    "set up meeting": "setup meeting", "set a meeting": "setup meeting",
    "schedule meeting": "setup meeting", "arrange meeting": "setup meeting",
    "what is on my screen": "what's on my screen",
    "read my screen": "read this screen",
    "move my mouth": "move my mouse", "move the mouth": "move the mouse",
    "scroll dawn": "scroll down", "clique": "click",
}

VERBS = ["open", "play", "call", "message", "email", "search", "close",
         "launch", "remind", "note", "weather", "volume", "pause", "stop",
         "research", "setup", "book", "find", "draft", "read", "check",
         "move", "wiggle", "click", "scroll", "type", "write", "drag",
         "press", "tap"]
TARGETS = ["chrome", "youtube", "whatsapp", "spotify", "gmail", "facebook",
           "instagram", "chess", "lichess", "vscode", "notepad", "calculator",
           "explorer", "terminal", "discord", "zoom", "teams", "weather",
           "reminder", "timer", "email", "inbox", "meeting", "screen",
           "mouse", "cursor", "keyboard", "desktop"]


def edit_distance(a: str, b: str) -> int:
    m, n = len(a), len(b)
    if not m:
        return n
    if not n:
        return m
    prev = list(range(n + 1))
    for i in range(1, m + 1):
        cur = [i]
        for j in range(1, n + 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1,
                           prev[j - 1] + (0 if a[i - 1] == b[j - 1] else 1)))
        prev = cur
    return prev[n]


def _fuzzy_token(token: str, vocab: list[str]) -> str | None:
    """Closest vocab word within edit distance 2 (same first letter for
    short words), else None."""
    t = token.lower()
    if t in vocab or len(t) < 3:
        return None
    best, best_d = None, 3
    for v in vocab:
        if abs(len(v) - len(t)) > 2:
            continue
        if len(t) <= 5 and v[0] != t[0]:
            continue
        d = edit_distance(t, v)
        if d < best_d:
            best, best_d = v, d
    return best if best_d <= (1 if len(t) <= 3 else 2) else None


def correct_transcript(text: str, config: dict | None = None) -> tuple[str, bool, bool]:
    """Return (corrected, changed, sensitive_target_changed).
    sensitive = a contact name/number token was altered (caller confirms)."""
    original = (text or "").strip()
    if not original:
        return original, False, False
    out = " " + original.lower() + " "
    for wrong, right in sorted(MISHEARINGS.items(), key=lambda kv: -len(kv[0])):
        out = re.sub(rf"\b{re.escape(wrong)}\b", right, out)
    out = out.strip()

    contacts = []
    for c in (config or {}).get("contacts") or []:
        if isinstance(c, dict) and c.get("name"):
            contacts.extend(str(c["name"]).lower().split())
    tokens = out.split()
    sensitive = False
    KNOWN_FIRST = set(VERBS) | {"what", "how", "who", "when", "where", "why",
                                "calculate", "compute", "check", "remember",
                                "forget", "hello", "hi", "hey", "good", "help",
                                "lock", "sleep", "restart", "shutdown", "timer",
                                "note", "add", "convert", "tell", "show", "any",
                                "explain", "teach", "lecture", "stop", "next",
                                "pause", "resume", "end", "draft", "research",
                                "move", "wiggle", "click", "scroll", "type",
                                "write", "drag", "press", "tap", "can",
                                # exact commands fuzzy matching must never
                                # "fix" (mute -> move was a real bug)
                                "mute", "unmute", "reply", "seo", "audit",
                                "keyword", "keywords", "battery", "weather",
                                "previous", "select", "copy", "paste", "cut",
                                "undo", "redo", "jarvis", "please"}
    STOP = {"the", "my", "me", "in", "on", "to", "a", "an", "is", "it",
            "of", "for", "and", "please", "time", "date", "music", "song"}
    for i, tok in enumerate(tokens):
        clean = tok.strip(".,!?")
        if i == 0:
            if clean in KNOWN_FIRST:
                continue
            fixed = _fuzzy_token(clean, VERBS)
            if fixed:
                tokens[i] = fixed
            continue
        # Only fuzzy-fix the target right after an action verb, or after "on"
        prev = tokens[i - 1].lower().strip(".,!?")
        if prev not in ("open", "launch", "play", "call", "message", "email", "on", "close"):
            continue
        if clean in contacts or clean in STOP or clean in TARGETS:
            continue
        fixed = _fuzzy_token(clean, TARGETS)
        if fixed and fixed != clean:
            if any(edit_distance(clean, c) <= 2 for c in contacts):
                sensitive = True
            tokens[i] = fixed
    corrected = " ".join(tokens)
    # Preserve capitalisation-ish: commands are case-insensitive downstream.
    changed = corrected.lower() != original.lower()
    return (corrected if changed else original), changed, sensitive


KNOWN_INTENT = re.compile(
    r"^(open|launch|close|play|pause|stop|volume|mute|unmute|next|previous|"
    r"call|message|email|search|remind|note|timer|weather|read|check|"
    r"setup|research|draft|book|find|remember|forget|lock|sleep|restart|"
    r"move|wiggle|click|scroll|type|write|drag|press|tap|reply|seo|audit|keyword|"
    r"shutdown|help|what|how|who|when|where|why|calculate|convert)\b", re.I)


def looks_like_command(text: str) -> bool:
    return bool(KNOWN_INTENT.match((text or "").strip()))
