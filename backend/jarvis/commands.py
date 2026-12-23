"""Deterministic command router with safe calculator and unit conversion."""
from __future__ import annotations

import ast
import asyncio
import math
import operator
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, quote_plus

from . import platform_auto
from .accounts import EmailService, normalize_phone, resolve_contact, whatsapp_url
from .content import audit_markdown, fetch_and_audit, generate_content, save_content
from .correction import correct_transcript, looks_like_command
from .cloud import cloud_chat, provider as cloud_provider
from .execution import ExecutionEngine
from .images import ImageService
from .i18n import (concise_reply, execution_mode, normalize_urdu_command,
                   reply_language)
from .i18n import t as tr
from .state import build_system_prompt, telemetry

WEBSITES = {
    "google": "https://www.google.com", "youtube": "https://www.youtube.com",
    "github": "https://github.com", "gmail": "https://mail.google.com",
    "facebook": "https://www.facebook.com", "instagram": "https://www.instagram.com",
    "twitter": "https://x.com", "x": "https://x.com", "whatsapp": "https://web.whatsapp.com",
    "chatgpt": "https://chatgpt.com", "wikipedia": "https://www.wikipedia.org",
    "amazon": "https://www.amazon.com", "netflix": "https://www.netflix.com",
    "linkedin": "https://www.linkedin.com", "reddit": "https://www.reddit.com",
    "hajvery": "https://hajverycollege.com", "hajvery college": "https://hajverycollege.com",
    "chess": "https://www.chess.com", "lichess": "https://lichess.org",
    "spotify": "https://open.spotify.com", "whatsapp web": "https://web.whatsapp.com",
    "google maps": "https://maps.google.com", "maps": "https://maps.google.com",
    "drive": "https://drive.google.com", "google drive": "https://drive.google.com",
    "docs": "https://docs.google.com", "canva": "https://www.canva.com",
    "daraz": "https://www.daraz.pk", "olx": "https://www.olx.com.pk",
    "speedtest": "https://www.speedtest.net", "twitch": "https://www.twitch.tv",
    "tiktok": "https://www.tiktok.com", "pinterest": "https://www.pinterest.com",
    "quora": "https://www.quora.com", "stackoverflow": "https://stackoverflow.com",
    "stack overflow": "https://stackoverflow.com", "zoom": "https://zoom.us",
    "teams": "https://teams.microsoft.com", "outlook": "https://outlook.live.com",
    "yahoo": "https://www.yahoo.com", "bing": "https://www.bing.com",
    "duckduckgo": "https://duckduckgo.com", "cricbuzz": "https://www.cricbuzz.com",
}


def resolve_open_url(target: str) -> str | None:
    """Map an 'open X' target to a URL, or None if it looks like an app name.
    Handles voice forms: 'chess dot com', 'chess.com website', 'www.chess.com'."""
    t = (target or "").strip().lower().strip(" .!?")
    t = re.sub(r"\s+(website|site|web ?site|page|app)$", "", t).strip()
    t = re.sub(r"\s+dot\s+", ".", t)          # chess dot com -> chess.com
    t = re.sub(r"\s*\.\s*", ".", t)          # chess . com -> chess.com
    if t in WEBSITES:
        return WEBSITES[t]
    bare = re.sub(r"^https?://", "", t)
    if re.fullmatch(r"(www\.)?[a-z0-9-]+(\.[a-z0-9-]+)+(/[\S]*)?", bare) and \
            re.search(r"\.[a-z]{2,}(/|$)", bare):
        return "https://" + bare
    return None

HELP_TEXT = (
    "I live in your system, Sir, and I can act on it. "
    "Mouse and screen: 'move my mouse', 'click the Play button', 'scroll down', "
    "'type hello', 'what\'s on my screen'. "
    "Tasks: open apps and any website, play a YouTube video or Spotify song, "
    "play chess against a bot, set up meetings, set alarms/reminders/timers, "
    "research a topic into a note. "
    "Communication: read your emails and draft replies (I confirm before sending), "
    "read visible WhatsApp chats on screen and draft replies for you to send, "
    "open call screens. "
    "SEO and content: 'SEO audit hajverycollege.com', 'write a blog post about "
    "digital marketing', 'keyword ideas for computer courses', 'write a social "
    "post about admissions'. "
    "Teaching: 'explain digital marketing to my students' starts Lecture Mode. "
    "Interface: 'activate crimson mode' for the red HUD, 'jarvis mode' for cyan. "
    "Plus weather, time, battery, system status, memory, notes, to-dos, "
    "calculator and unit conversion. Normal tasks I do immediately; "
    "confidential things — passwords, OTPs, banking, sending, deleting — "
    "I always ask you first."
)

_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
        ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod,
        ast.Pow: operator.pow, ast.USub: operator.neg, ast.UAdd: operator.pos}
_FUNCS = {"sqrt": math.sqrt, "abs": abs, "round": round, "sin": math.sin, "cos": math.cos,
          "tan": math.tan, "log": math.log, "log10": math.log10, "floor": math.floor, "ceil": math.ceil}
_CONSTS = {"pi": math.pi, "e": math.e}


def safe_eval(expr: str) -> float:
    """Evaluate an arithmetic expression via AST whitelist. Raises ValueError."""
    expr = expr.strip().replace("^", "**").replace(",", "")
    expr = re.sub(r"\bpercent\b", "%", expr, flags=re.I)
    expr = re.sub(r"(\d+(?:\.\d+)?)\s*%\s*of\s*", r"(\1/100)*", expr, flags=re.I)
    expr = re.sub(r"(\d+(?:\.\d+)?)\s*%", r"(\1/100)", expr)
    if not expr or len(expr) > 200 or re.search(r"[;_'\"]|__", expr):
        raise ValueError("invalid expression")
    tree = ast.parse(expr, mode="eval")

    def walk(node):
        if isinstance(node, ast.Expression):
            return walk(node.body)
        if isinstance(node, ast.Constant):
            if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
                return float(node.value)
            raise ValueError("only numbers allowed")
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            left, right = walk(node.left), walk(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > 100:
                raise ValueError("exponent too large")
            return _OPS[type(node.op)](left, right)
        if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](walk(node.operand))
        if isinstance(node, ast.Name) and node.id in _CONSTS:
            return _CONSTS[node.id]
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUNCS \
                and not node.keywords:
            return float(_FUNCS[node.func.id](*[walk(a) for a in node.args]))
        raise ValueError("disallowed expression")

    result = walk(tree)
    if not math.isfinite(result):
        raise ValueError("result is not finite")
    return result


_UNITS = {  # unit -> (dimension, factor to base)
    "km": ("length", 1000.0), "kilometer": ("length", 1000.0), "kilometers": ("length", 1000.0),
    "m": ("length", 1.0), "meter": ("length", 1.0), "meters": ("length", 1.0), "metre": ("length", 1.0),
    "cm": ("length", 0.01), "mm": ("length", 0.001),
    "mile": ("length", 1609.344), "miles": ("length", 1609.344), "mi": ("length", 1609.344),
    "yard": ("length", 0.9144), "yards": ("length", 0.9144), "foot": ("length", 0.3048),
    "feet": ("length", 0.3048), "ft": ("length", 0.3048), "inch": ("length", 0.0254),
    "inches": ("length", 0.0254), "in": ("length", 0.0254),
    "kg": ("mass", 1.0), "kilogram": ("mass", 1.0), "kilograms": ("mass", 1.0),
    "g": ("mass", 0.001), "gram": ("mass", 0.001), "grams": ("mass", 0.001),
    "lb": ("mass", 0.45359237), "lbs": ("mass", 0.45359237), "pound": ("mass", 0.45359237),
    "pounds": ("mass", 0.45359237), "ounce": ("mass", 0.028349523125), "ounces": ("mass", 0.028349523125),
    "l": ("volume", 1.0), "liter": ("volume", 1.0), "liters": ("volume", 1.0), "litre": ("volume", 1.0),
    "ml": ("volume", 0.001), "gallon": ("volume", 3.785411784), "gallons": ("volume", 3.785411784),
}


def convert_units(value: float, from_unit: str, to_unit: str) -> float:
    f, t = from_unit.lower(), to_unit.lower()
    temps = {"c", "celsius", "f", "fahrenheit", "k", "kelvin"}
    if f in temps and t in temps:
        celsius = {"c": value, "celsius": value,
                   "f": (value - 32) * 5 / 9, "fahrenheit": (value - 32) * 5 / 9,
                   "k": value - 273.15, "kelvin": value - 273.15}[f]
        return {"c": celsius, "celsius": celsius, "f": celsius * 9 / 5 + 32,
                "fahrenheit": celsius * 9 / 5 + 32, "k": celsius + 273.15, "kelvin": celsius + 273.15}[t]
    if f not in _UNITS or t not in _UNITS:
        raise ValueError(f"unknown unit '{from_unit}' or '{to_unit}'")
    if _UNITS[f][0] != _UNITS[t][0]:
        raise ValueError("incompatible units")
    return value * _UNITS[f][1] / _UNITS[t][1]


def _fmt_num(v: float) -> str:
    return str(int(v)) if float(v).is_integer() and abs(v) < 1e15 else f"{v:.6g}"


def parse_reminder(text: str, now: datetime | None = None) -> tuple[datetime, str] | None:
    """Parse 'remind me in N minutes/hours/seconds to X' and '... tomorrow at H PM to X'."""
    now = now or datetime.now(timezone.utc)
    local_now = datetime.now().astimezone()
    m = re.search(r"remind me in (\d+(?:\.\d+)?)\s*(second|minute|hour|day)s?\s*(?:to\s+)?(.+)", text, re.I)
    if m:
        amount, unit, what = float(m.group(1)), m.group(2).lower(), m.group(3).strip(" .")
        delta = {"second": timedelta(seconds=amount), "minute": timedelta(minutes=amount),
                 "hour": timedelta(hours=amount), "day": timedelta(days=amount)}[unit]
        return now + delta, what
    m = re.search(r"remind me (tomorrow|today)?\s*at (\d{1,2})(?::(\d{2}))?\s*(am|pm)?\s*(?:to\s+)?(.+)", text, re.I)
    if m:
        day_word, hour, minute, ampm, what = m.group(1), int(m.group(2)), int(m.group(3) or 0), m.group(4), m.group(5).strip(" .")
        if ampm:
            if ampm.lower() == "pm" and hour < 12:
                hour += 12
            if ampm.lower() == "am" and hour == 12:
                hour = 0
        target = local_now.replace(hour=hour % 24, minute=minute, second=0, microsecond=0)
        if (day_word and day_word.lower() == "tomorrow") or target <= local_now:
            target += timedelta(days=1)
        return target.astimezone(timezone.utc), what
    return None


def _accepts_kind(obj) -> bool:
    import inspect
    try:
        return "kind" in inspect.signature(obj.click_target).parameters
    except Exception:
        return False


class CommandRouter:
    def __init__(self, db, config_store, hub, ollama, weather, logger, email_service=None,
                 agent=None, screen=None, desktop=None, security=None):
        self.db, self.config_store, self.hub = db, config_store, hub
        self.ollama, self.weather, self.logger = ollama, weather, logger
        self.email = email_service or EmailService(config_store)
        self.agent = agent
        self.screen = screen
        self.desktop = desktop
        self.execution = (ExecutionEngine(desktop, hub, logger, config_store)
                          if desktop is not None else None)
        self.images = ImageService(config_store, hub, logger)
        self.security = security
        # Drafts awaiting the user's confirmation (confidential rule):
        # key = normalised command text, value = draft payload.
        self._pending_drafts: dict[str, dict] = {}
        self.whatsapp_wait_s = 4.0  # let WhatsApp Web load before reading

    def _result(self, reply, action="none", success=True, data=None, **extra):
        return {"reply": reply, "action": action, "success": success, "data": data or {}, **extra}

    async def _ai_text(self, system: str, user: str, num_predict: int = 350) -> str:
        """LLM text or '' if model unavailable (callers fall back honestly)."""
        try:
            status = await self.ollama.status()
            if status.get("available") and status.get("model_present"):
                ai = await self.ollama.chat(
                    [{"role": "system", "content": system},
                     {"role": "user", "content": user}],
                    num_predict=num_predict, num_ctx=4096, temperature=0.6)
                if ai.get("success") and ai.get("reply"):
                    return ai["reply"].strip()
        except Exception:  # noqa: BLE001
            pass
        return ""

    @staticmethod
    def _draft_instruction(verb: str, rest: str) -> str:
        verb = (verb or "").lower()
        rest = (rest or "").strip(" .")
        if verb.startswith("agree"):
            return f"Agree politely. {rest}".strip()
        if verb.startswith("declin") or verb.startswith("refus"):
            return f"Decline politely and professionally. {rest}".strip()
        if verb.startswith("thank"):
            return f"Thank them warmly. {rest}".strip()
        return rest

    async def _youtube_top_video(self, query: str) -> str:
        """First video result URL (autoplay), via search-page HTML; no API key.
        Falls back to the search results page."""
        search_url = f"https://www.youtube.com/results?search_query={quote_plus(query)}"
        try:
            import httpx
            async with httpx.AsyncClient(timeout=6.0, trust_env=False, follow_redirects=True,
                                         headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}) as client:
                resp = await client.get(search_url)
                resp.raise_for_status()
                ids = re.findall(r'"videoId":"([A-Za-z0-9_-]{11})"', resp.text)
                if ids:
                    return f"https://www.youtube.com/watch?v={ids[0]}&autoplay=1"
        except Exception:  # noqa: BLE001 - fallback below
            pass
        return search_url

    # Named screen places -> (x fraction, y fraction). Corners are inset
    # so the pyautogui corner failsafe is never tripped.
    _PLACES = {
        "center": (0.5, 0.5), "centre": (0.5, 0.5), "middle": (0.5, 0.5),
        "top left": (0.08, 0.08), "top right": (0.92, 0.08),
        "bottom left": (0.08, 0.92), "bottom right": (0.92, 0.92),
        "top": (0.5, 0.08), "bottom": (0.5, 0.92),
        "left": (0.08, 0.5), "right": (0.92, 0.5),
        "top center": (0.5, 0.08), "top centre": (0.5, 0.08),
        "bottom center": (0.5, 0.92), "bottom centre": (0.5, 0.92),
    }
    _KEYS = {"enter", "return", "escape", "esc", "tab", "space", "backspace",
             "delete", "del", "home", "end", "page up", "page down",
             "pageup", "pagedown", "up", "down", "left", "right",
             "up arrow", "down arrow", "left arrow", "right arrow",
             "shift", "ctrl", "control", "alt", "win", "windows", "caps lock"}

    @classmethod
    def is_desktop_command(cls, low: str) -> bool:
        """Natural desktop phrasings that must NEVER fall to plain chat."""
        if re.match(r"(move|wiggle|shake)( (my|the))? (mouse|cursor|pointer)\b", low):
            return True
        if re.match(r"(show|prove|demonstrate)\b.*\b(control|move)\b.*\b(mouse|screen|cursor)\b", low):
            return True
        if re.match(r"(click|double[ -]?click|right[ -]?click|middle[ -]?click|tap)\b", low):
            return True
        if re.match(r"scroll\b", low) or low in ("page down", "page up"):
            return True
        if re.match(r"(type|write)(?! down\b)(?! (an? )?(\w+ )?(email|letter|note|essay|story|poem|message|blog|article|post|ad|advertisement|script|caption|content)\b) .+", low):
            return True
        if re.match(r"press .+", low) or re.match(r"drag\b", low):
            return True
        if low in ("select all", "copy", "paste", "cut", "undo", "redo"):
            return True
        return False

    def _desktop_command(self, raw: str, low: str, sir: str) -> dict:
        """Synchronous desktop action (run in thread). Logs every step."""
        d = self.desktop
        try:
            # --- demo / wiggle / move mouse ---
            if re.match(r"(wiggle|shake)( (my|the))? (mouse|cursor|pointer)", low) or \
                    re.match(r"move (my|the) (mouse|cursor|pointer)( around| in a circle| please)?$", low) or \
                    re.match(r"(show|prove|demonstrate)\b.*\b(control|move)\b.*\b(mouse|screen|cursor)\b", low) or \
                    low in ("move mouse", "move my mouse"):
                res = d.demo_move() if hasattr(d, "demo_move") else {"success": False}
                if isinstance(res, dict) and res.get("success"):
                    return {"reply": f"Mouse mere control mein hai, {sir}. "
                                     "Task bolein — click, type, WhatsApp, kuch bhi.",
                            "success": True, "data": res}
                return {"reply": (res.get("reason") if isinstance(res, dict) else None) or
                        f"I couldn't move the mouse, {sir}. Check Full control is on.",
                        "success": False}
            m = re.match(r"move (?:my |the )?(?:mouse|cursor|pointer) to (?:the )?(.+)$", low)
            if m:
                place = m.group(1).strip()
                if place in self._PLACES:
                    size = d.screen_size() if hasattr(d, "screen_size") else None
                    if not size:
                        return {"reply": f"I couldn't read your screen size, {sir}.",
                                "success": False}
                    fx, fy = self._PLACES[place]
                    res = d.move_to(int(size[0] * fx), int(size[1] * fy))
                    ok = res.get("success", True) if isinstance(res, dict) else bool(res)
                    return {"reply": f"Mouse at the {place}, {sir}." if ok else
                            (res.get("reason") or f"Mouse move failed, {sir}."),
                            "success": bool(ok)}
                coord = re.match(r"(\d+)\s*[,x ]\s*(\d+)$", place)
                if coord:
                    res = d.move_to(int(coord.group(1)), int(coord.group(2)))
                    ok = res.get("success", True) if isinstance(res, dict) else bool(res)
                    return {"reply": f"Mouse moved, {sir}." if ok else
                            (res.get("reason") or f"Mouse move failed, {sir}."),
                            "success": bool(ok)}
                # Named UI target: move onto it without clicking.
                hit = d.locate(place) if hasattr(d, "locate") else None
                if hit:
                    res = d.move_to(hit["x"], hit["y"])
                    ok = res.get("success", True) if isinstance(res, dict) else bool(res)
                    return {"reply": f"Mouse over {place}, {sir}." if ok else
                            f"Mouse move failed, {sir}.", "success": bool(ok)}
                return {"reply": f"I couldn't find '{place}' on your screen, {sir}. "
                                 "Try 'move mouse to center' or name a visible button.",
                        "success": False}
            m = re.match(r"move (?:my |the )?(?:mouse|cursor|pointer) (left|right|up|down)"
                         r"(?: (\d+)(?: pixels)?| a little| a bit)?$", low)
            if m:
                dist = int(m.group(2) or 200)
                dx, dy = {"left": (-dist, 0), "right": (dist, 0),
                          "up": (0, -dist), "down": (0, dist)}[m.group(1)]
                pos = d.position() if hasattr(d, "position") else None
                if not pos:
                    return {"reply": f"I couldn't read the mouse position, {sir}.",
                            "success": False}
                res = d.move_to(pos[0] + dx, pos[1] + dy)
                ok = res.get("success", True) if isinstance(res, dict) else bool(res)
                return {"reply": f"Moved {m.group(1)}, {sir}." if ok else
                        f"Mouse move failed, {sir}.", "success": bool(ok)}
            # --- scroll ---
            if low in ("page down", "scroll page down"):
                d.press("pagedown")
                return {"reply": f"Page down, {sir}.", "success": True}
            if low in ("page up", "scroll page up"):
                d.press("pageup")
                return {"reply": f"Page up, {sir}.", "success": True}
            m = re.match(r"scroll to (?:the )?(top|bottom)(?: of (?:the )?(?:page|screen))?$", low)
            if m:
                d.press("home" if m.group(1) == "top" else "end")
                return {"reply": f"Scrolled to the {m.group(1)}, {sir}.", "success": True}
            m = re.match(r"scroll (down|up)(?: (\d+)| a little| a bit| more| please)?$", low)
            if m:
                clicks = int(m.group(2) or (2 if "little" in low or "bit" in low else 5))
                d.scroll(-clicks if m.group(1) == "down" else clicks)
                return {"reply": f"Scrolled {m.group(1)}, {sir}.", "success": True}
            if low == "scroll":
                d.scroll(-5)
                return {"reply": f"Scrolled down, {sir}.", "success": True}
            # --- type / write ---
            m = re.match(r"(?:type|write)(?: out| in)? (.+)$", raw, re.I)
            if m and not re.match(r"write down\b", low):
                text = m.group(1).strip(" \"'")
                if re.search(r"password|otp|one[- ]time code", text, re.I):
                    return {"reply": f"I never type passwords or OTPs, {sir} — "
                                     "please enter that yourself.", "success": False}
                d.type_text(text)
                return {"reply": f"Typed it, {sir}.", "success": True}
            # --- editing shortcuts ---
            shortcuts = {"select all": ("ctrl", "a"), "copy": ("ctrl", "c"),
                         "paste": ("ctrl", "v"), "cut": ("ctrl", "x"),
                         "undo": ("ctrl", "z"), "redo": ("ctrl", "y")}
            if low in shortcuts:
                d.hotkey(*shortcuts[low])
                return {"reply": f"Done, {sir}.", "success": True}
            # --- drag ---
            m = re.match(r"drag (?:the )?(.+?) to (?:the )?(.+)$", low)
            if m and m.group(1) not in ("down", "up", "left", "right"):
                src = d.locate(m.group(1)) if hasattr(d, "locate") else None
                dst = d.locate(m.group(2)) if hasattr(d, "locate") else None
                if src and dst:
                    d.move_to(src["x"], src["y"])
                    res = d.drag_to(dst["x"], dst["y"])
                    ok = res.get("success", True) if isinstance(res, dict) else bool(res)
                    return {"reply": f"Dragged {m.group(1)} to {m.group(2)}, {sir}."
                            if ok else f"Drag failed, {sir}.", "success": bool(ok)}
                return {"reply": f"I couldn't find both drag targets on screen, {sir} — "
                                 f"'{m.group(1)}' and '{m.group(2)}' must be visible.",
                        "success": False}
            m = re.match(r"drag (down|up|left|right)(?: (\d+))?$", low)
            if m:
                dist = int(m.group(2) or 300)
                dx, dy = {"left": (-dist, 0), "right": (dist, 0),
                          "up": (0, -dist), "down": (0, dist)}[m.group(1)]
                pos = d.position() if hasattr(d, "position") else None
                if not pos:
                    return {"reply": f"I couldn't read the mouse position, {sir}.",
                            "success": False}
                res = d.drag_to(pos[0] + dx, pos[1] + dy)
                ok = res.get("success", True) if isinstance(res, dict) else bool(res)
                return {"reply": f"Dragged {m.group(1)}, {sir}." if ok else
                        f"Drag failed, {sir}.", "success": bool(ok)}
            # --- press: key/combo vs button target ---
            m = re.match(r"press (?:the )?(.+)$", low)
            if m:
                arg = re.sub(r" (button|icon|link|key)$", "", m.group(1)).strip()
                keys = [k.strip() for k in re.split(r"\+| and ", arg) if k.strip()]
                is_key = (arg in self._KEYS or re.fullmatch(r"f\d{1,2}", arg)
                          or (len(keys) > 1 and all(
                              k in self._KEYS or len(k) == 1 for k in keys)))
                if is_key:
                    norm = {"return": "enter", "esc": "escape", "del": "delete",
                            "page up": "pageup", "page down": "pagedown",
                            "up arrow": "up", "down arrow": "down",
                            "left arrow": "left", "right arrow": "right",
                            "control": "ctrl", "windows": "win"}
                    keys = [norm.get(k, k) for k in keys]
                    if len(keys) > 1:
                        d.hotkey(*keys)
                    else:
                        d.press(keys[0])
                    return {"reply": f"Pressed {'+'.join(keys)}, {sir}.", "success": True}
                result = d.click_target(arg)
                ok = result.get("success") if isinstance(result, dict) else bool(result)
                return {"reply": f"Pressed {arg}, {sir}." if ok else
                        f"I couldn't find '{arg}' on your screen, {sir}.",
                        "success": bool(ok)}
            # --- click / tap ---
            if low in ("click", "click here", "left click"):
                res = d.click()
                ok = res.get("success", True) if isinstance(res, dict) else bool(res)
                return {"reply": f"Clicked, {sir}." if ok else f"Click failed, {sir}.",
                        "success": bool(ok)}
            m = re.match(r"(double|right|middle)[ -]?click (?:on )?(?:the )?(.+)$", low)
            kind = m.group(1) if m else "click"
            if m:
                target = re.sub(r" (button|icon|link)$", "", m.group(2)).strip()
            else:
                cm = re.match(r"(?:click|tap) (?:on )?(?:the )?(.+?)(?: button| icon| link)?$", low)
                target = cm.group(1).strip() if cm else ""
            if not target:
                return {"reply": f"Click what, {sir}? Name a visible button, "
                                 "or say 'click here'.", "success": False}
            result = d.click_target(
                target,
                button=kind if kind in ("right", "middle") else "left",
                clicks=2 if kind == "double" else 1)
            if isinstance(result, dict):
                if result.get("success"):
                    return {"reply": f"Clicked {target}, {sir}.", "success": True,
                            "data": result}
                return {"reply": result.get("reply") or result.get("reason") or
                        f"I couldn't find '{target}' on your screen, {sir}. "
                        "Make sure it's visible and try again, or tell me where it is.",
                        "success": False, "data": result}
            return {"reply": f"Clicked {target}, {sir}." if result else
                    f"I couldn't find '{target}' on your screen, {sir}.",
                    "success": bool(result)}
        except Exception as exc:  # noqa: BLE001
            self.logger.exception("desktop command failed")
            return {"reply": f"Desktop control failed at that step, {sir}: {exc}. "
                             "Check Full control is on and try again.",
                    "success": False}

    async def _brain_chat(self, cfg, messages, num_predict=300):
        """Free local brain by default; optional cloud only if the user
        explicitly enabled it in Advanced settings. Falls back to local."""
        if cloud_provider(cfg) != "local":
            cloud = await cloud_chat(cfg, messages, num_predict=num_predict)
            if cloud.get("success"):
                return cloud
            self.hub.publish("log", {"level": "warn",
                                     "message": cloud.get("reason", "")})
        status = await self.ollama.status()
        if status["available"] and status.get("model_present"):
            return await self.ollama.chat(messages, num_predict=num_predict,
                                          temperature=0.1)
        return {"success": False, "reply": ""}

    async def _general_agent(self, raw: str, cfg, sir: str):
        import json as _json
        history = []
        for step_no in range(1, 13):
            if self.desktop is not None and hasattr(self.desktop, "stopped") \
                    and self.desktop.stopped():
                return self._result(tr(cfg, "stopped", sir), "execution",
                                    success=False)
            screen_text = ""
            try:
                screen_text = await asyncio.to_thread(self.desktop.ocr_text)
            except Exception:  # noqa: BLE001
                screen_text = ""
            context = ""
            if self.screen is not None:
                context = (self.screen.context().get("text") or "")[:800]
            plan = await self._brain_chat(cfg, [
                {"role": "system", "content":
                 "You control a Windows PC by cursor. Reply ONLY one JSON "
                 "object: {\"action\": \"click_text|type|press|hotkey|scroll|"
                 "wait|open_url|read_screen|done\", ...}. click_text{target}, "
                 "type{text}, press{key}, hotkey{keys}, scroll{amount}, "
                 "wait{seconds}, open_url{url}, done{summary}. "
                 "NEVER passwords/OTP/payment, NEVER send message/email "
                 "(stop and use done asking confirmation), NEVER delete. "
                 "One small step at a time based on screen text."},
                {"role": "user", "content":
                 f"Task: {raw}\nSteps done: {history}\n"
                 f"Screen text now: {screen_text[:1500]}\n"
                 f"Recent screen context: {context}"}], num_predict=200)
            if not plan.get("success"):
                return None  # brain offline: fall through to normal chat
            text_plan = plan["reply"].strip()
            start_i, end_i = text_plan.find("{"), text_plan.rfind("}")
            if start_i < 0 or end_i <= start_i:
                return None
            try:
                step = _json.loads(text_plan[start_i:end_i + 1])
            except Exception:  # noqa: BLE001
                return None
            action = str(step.get("action") or "")
            if action == "done":
                summary = str(step.get("summary") or tr(cfg, "done", sir))
                return self._result(concise_reply(summary, cfg), "execution",
                                    data={"steps": history})
            if action == "read_screen":
                history.append("read_screen")
                continue
            result = await asyncio.to_thread(
                self.execution.run_steps, [step], sir)
            history.append(action)
            if not result["success"]:
                return self._result(result["reply"], "execution",
                                    success=False,
                                    data={"steps": history,
                                          **(result.get("data") or {})})
            await asyncio.sleep(0.6)
        return self._result(
            f"12 steps ho gaye, {sir} — task lamba hai. 'Stop task' ya "
            "agle step ki hidayat dein.", "execution", success=False,
            data={"steps": history})

    async def handle(self, text: str, confirm: bool = False,
                     speaker_matched: bool | None = None) -> dict:
        raw = (text or "").strip()
        # Security gates (v2.1.0): PIN lock + enrolled-voice only.
        if self.security is not None:
            self.security.check_idle()
            low0 = raw.lower()
            if low0 in ("lock jarvis", "jarvis lock karo", "lock karo"):
                self.security.lock()
                return self._result("JARVIS lock ho gaya, Sir. PIN se khulega.",
                                    "lock", data={"locked": True})
            if self.security.locked:
                return self._result(
                    "JARVIS locked hai, Sir — pehle PIN likhein.",
                    "locked", success=False, data={"locked": True})
            self.security.touch()
            cfg_sec = self.config_store.get().get("security", {})
            if cfg_sec.get("voice_auth_enabled") and speaker_matched is False:
                self.hub.publish("log", {"level": "warn", "message":
                    "🔒 Unknown voice command ignored"})
                return self._result(
                    "Aawaz pehchani nahi gayi — command ignore kar di, Sir.",
                    "voice_auth", success=False)
        cfg = self.config_store.get()
        sir = cfg.get("user", {}).get("address_form", "Sir")
        if not raw:
            return self._result(f"I didn't catch that, {sir}.", success=False)
        # Auto-correct mishearing/typos before routing (v2.0.6).
        corrected, was_corrected, sensitive = correct_transcript(raw, cfg)
        if was_corrected:
            self.hub.publish("log", {"level": "info",
                                     "message": f'Heard: "{raw}" -> Understood: "{corrected}"'})
            if sensitive and not confirm:
                return self._result(
                    f"I heard '{raw}', {sir} — did you mean '{corrected}'? "
                    "The name may have changed, so please confirm.",
                    "correction_confirm", success=False, needs_confirmation=True)
            raw = corrected
        low = re.sub(r"^(jarvis|hey jarvis|ok jarvis)[,\s]+", "", raw.lower()).strip(" .!?")
        low_unstripped = low  # "can you move my mouse?" is a capability ask
        low = re.sub(r"^(please|can you|could you|would you|kindly)[,\s]+", "", low).strip(" .!?")
        raw = re.sub(r"^(please|can you|could you|would you|kindly)[,\s]+", "", raw, flags=re.I).strip()
        # Urdu / Roman Urdu -> canonical command (v2.1.0). Body text kept.
        detail_requested = False
        normalized = normalize_urdu_command(raw)
        if normalized and normalized.lower() != raw.lower():
            self.hub.publish("log", {"level": "info",
                                     "message": f'Urdu samjha: "{raw}" -> "{normalized}"'})
            raw = normalized
            low = re.sub(r"^(jarvis|hey jarvis|ok jarvis)[,\s]+", "",
                         raw.lower()).strip(" .!?")
            low_unstripped = low
        if raw.lower().startswith("detail:"):
            detail_requested = True
            raw = raw[7:].strip()
            low = raw.lower().strip(" .!?")
        self.hub.publish("log", {"level": "info", "message": f"Command received: {raw[:200]}"})

        # Language / reply-length / execution / mini toggles (v2.1.0)
        m = re.match(r"set language (en|ur|mix)$", low)
        if m:
            self.config_store.update({"general": {"language": m.group(1)}})
            cfg = self.config_store.get()
            return self._result(tr(cfg, "language_set", sir), "language",
                                data={"language": m.group(1)})
        if low == "set reply length concise":
            self.config_store.update({"general": {"reply_length": "concise"}})
            return self._result(tr(cfg, "concise_on", sir), "reply_length")
        if low in ("execution mode on", "execution mode off"):
            on = low.endswith("on")
            self.config_store.update({"general": {"execution_mode": on}})
            return self._result(tr(cfg, "execution_on" if on else "execution_off", sir),
                                "execution_mode", data={"execution_mode": on})
        if low in ("mini mode on", "mini mode off", "mini logo on",
                   "mini logo off", "show mini", "hide mini"):
            on = not low.endswith("off") and low != "hide mini"
            self.config_store.update({"general": {"mini_mode": on}})
            reply = (f"Mini logo screen par rahega, {sir}." if on
                     else f"Mini logo chupa diya, {sir}.")
            return self._result(reply, "mini_mode", data={"mini_mode": on})
        if low in ("thanks", "thank you", "shukriya"):
            return self._result(f"Khushi hui, {sir}.", "thanks")

        # Greetings / presence
        if low in ("are you there", "you there", "hello", "hi", "hey", "good morning",
                   "good afternoon", "good evening", "jarvis"):
            if "there" in low:
                return self._result(tr(cfg, "always", sir), "greeting")
            return self._result(tr(cfg, "greeting", sir), "greeting")
        if low in ("help", "what can you do", "commands", "show commands",
                   "what are your abilities", "what are your capabilities",
                   "what are your features", "how can you help",
                   "what can you do for me", "tell me what you can do"):
            if detail_requested:
                return self._result(HELP_TEXT, "help")
            return self._result(tr(cfg, "help_short", sir), "help")
        # "Can you move my mouse / control my screen / teach...?" — answer
        # from real capabilities, never an LLM "as an AI I can't" refusal.
        cap = re.match(r"can you (move|control|click|type|scroll|drag|see|watch|"
                       r"read my screen|play chess|teach|explain|set up|setup|"
                       r"call|message|email|open)\b", low_unstripped)
        if cap:
            verb = cap.group(1)
            desktop_on = bool(cfg.get("privacy", {}).get("desktop_automation"))
            if verb in ("move", "control", "click", "type", "scroll", "drag",
                        "see", "watch", "read my screen"):
                if desktop_on:
                    return self._result(
                        f"Yes, {sir} — I control your mouse, keyboard and screen "
                        "directly. Say 'move my mouse' and watch, or tell me "
                        "what to click, type or scroll.", "capability")
                return self._result(
                    f"Yes, {sir}, I can — desktop control is just switched off. "
                    "Enable Settings, Privacy, Full control, then say "
                    "'move my mouse' and I'll show you.", "capability")
            return self._result(
                f"Yes, {sir}, I can do that. Just tell me the details and "
                "I'll get on with it — confidential things I'll confirm first.",
                "capability")

        # Interface theme (v2.0.9): Crimson HUD <-> classic JARVIS cyan.
        # Frontend also intercepts this locally for instant switching; the
        # backend route persists it in config so it survives restarts.
        # Match on the unstripped text: the wake-word stripper above turns
        # "jarvis mode" into just "mode".
        raw_low = raw.lower().strip(" .!?")
        theme_m = re.match(
            r"(?:jarvis[,\s]+)?(?:activate|enable|switch to|turn on|start)?\s*"
            r"(crimson|red|jarvis|cyan|classic|normal)(?: mode| theme)?$",
            raw_low)
        if theme_m and ("mode" in raw_low or "theme" in raw_low
                        or "activate" in raw_low or "switch" in raw_low):
            mode = ("crimson" if theme_m.group(1) in ("crimson", "red")
                    else "jarvis")
            self.config_store.update({"appearance": {"theme_mode": mode}})
            reply = (f"Crimson Mode activated, {sir}." if mode == "crimson"
                     else f"JARVIS mode restored, {sir}.")
            return self._result(reply, "theme", data={"theme": mode})

        # Power actions (confirmation-gated)
        m = re.match(r"(lock|sleep|restart|reboot|shutdown|shut down)( (the|my) (pc|computer|system|laptop))?$", low)
        if m:
            action = {"reboot": "restart", "shut down": "shutdown"}.get(m.group(1), m.group(1))
            if not confirm:
                return self._result(f"Shall I {action} the system, {sir}? Please confirm.",
                                    "power", success=False, data={"power_action": action},
                                    needs_confirmation=True)
            res = platform_auto.power_action(action, cfg)
            return self._result(f"{action.capitalize()} initiated, {sir}." if res["success"] else res["reason"],
                                "power", success=res["success"], data=res)

        # Camera / microphone toggles -> frontend event
        m = re.match(r"(turn (on|off)|enable|disable|start|stop|toggle)\s+(the\s+)?(camera|microphone|mic)$", low)
        if m:
            device = "camera" if m.group(4) == "camera" else "microphone"
            verb = m.group(1)
            enabled = verb in ("turn on", "enable", "start")
            if verb == "toggle":
                enabled = not cfg.get("camera" if device == "camera" else "privacy", {}).get(
                    "enabled" if device == "camera" else "microphone_permission", False)
            if device == "camera":
                self.config_store.update({"camera": {"enabled": enabled}, "privacy": {"camera_permission": enabled}})
            else:
                self.config_store.update({"privacy": {"microphone_permission": enabled}})
            self.hub.publish("device_toggle", {"device": device, "enabled": enabled})
            return self._result(f"{device.capitalize()} {'on' if enabled else 'off'}, {sir}.",
                                f"{device}_toggle", data={"device": device, "enabled": enabled})

        # ---- Agent tasks: chess / meeting / research / screen / stop -----
        if low in ("stop task", "cancel task", "stop the task", "stop chess",
                   "stop playing", "stop agent"):
            stopped = self.agent.cancel() if self.agent else False
            return self._result("Task stopped, " + sir + "." if stopped
                                else f"No task is running, {sir}.", "agent_stop",
                                success=stopped)
        if re.search(r"\b(play|start)( a| the)? chess\b", low) or \
                low in ("play chess against a bot", "play against a chess bot",
                        "chess against a bot"):
            level_m = re.search(r"level (\d)", low)
            level = int(level_m.group(1)) if level_m else 3
            if not self.agent:
                return self._result(f"Agent tasks aren't available, {sir}.", "chess", success=False)
            result = self.agent.start_chess(level=level, sir=sir)
            return self._result(result["reply"], result["action"],
                                success=result["success"], data=result.get("data") or {})
        if re.search(r"\b(alarm|wake me)\b", low) and re.search(
                r"\b(set|setup|set up|create|alarm|wake)\b", low):
            from .agent import parse_alarm
            from datetime import timezone as _tz
            parsed_alarm = parse_alarm(raw)
            if parsed_alarm and parsed_alarm.get("cancel"):
                return self._result(f"Say 'cancel reminder' in the Memory tab to remove alarms, {sir}.",
                                    "alarm", success=False)
            if parsed_alarm:
                when = parsed_alarm["when"]
                label = parsed_alarm["label"]
                item = self.db.create("reminders", {
                    "text": f"⏰ Alarm: {label}" if label != "Alarm" else "⏰ Alarm",
                    "due_at": when.astimezone(_tz.utc).isoformat(), "done": 0})
                when_str = when.strftime("%A %d %B at %I:%M %p").replace(" 0", " ")
                return self._result(
                    f"Alarm set, {sir} — {when_str}. I'll sound and speak when it fires.",
                    "alarm", data={"alarm": item, "when": when.isoformat()})
            return self._result(f"I couldn't parse that alarm, {sir}. Try 'set alarm for 7am'.",
                                "alarm", success=False)
        if "meeting" in low and re.search(
                r"\b(setup|set up|schedule|arrange|book|create|fix|plan|organize|organise)\b", low):
            if not self.agent:
                return self._result(f"Agent tasks aren't available, {sir}.", "meeting", success=False)
            result = self.agent.setup_meeting(raw, sir=sir)
            return self._result(result["reply"], result["action"],
                                success=result["success"], data=result.get("data") or {})
        # ---- Real desktop control: his mouse, his screen (v2.0.7/8) ----
        if self.is_desktop_command(low) and not low.startswith("clickbait"):
            if not cfg.get("privacy", {}).get("desktop_automation"):
                return self._result(
                    f"Desktop control is off, {sir} — that's the only reason "
                    "I can't use your mouse yet. Turn on Full control in "
                    "Settings, Privacy, then say 'move my mouse' again.",
                    "desktop", success=False)
            if not self.desktop:
                return self._result(f"Desktop control isn't available in this build, {sir}.",
                                    "desktop", success=False)
            result = await asyncio.to_thread(self._desktop_command, raw, low, sir)
            return self._result(result["reply"], "desktop",
                                success=result["success"], data=result.get("data") or {})
        m = re.match(r"research (.+?)( and (make|save|write).*)?$", raw, re.I)
        if m:
            if not self.agent:
                return self._result(f"Agent tasks aren't available, {sir}.", "research", success=False)
            result = await self.agent.research_to_note(m.group(1).strip(), sir=sir)
            return self._result(result["reply"], result["action"],
                                success=result["success"], data=result.get("data") or {})
        if re.search(r"(what'?s on my screen|read (this|my) screen|what does this error say|"
                     r"help me with this|look at my screen|describe my screen)", low):
            if not self.screen:
                return self._result(f"Screen awareness isn't available, {sir}.", "screen", success=False)
            result = await self.screen.describe(raw)
            if result["success"]:
                return self._result(result["reply"], "screen", data=result)
            return self._result(result["reason"], "screen", success=False, data=result)
        # ---- v2.1.0: Execution Mode cursor recipes ----------------------
        if confirm and low in self._pending_drafts and \
                self._pending_drafts[low].get("kind") == "whatsapp_cursor":
            draft = self._pending_drafts.pop(low)
            if not self.execution:
                return self._result(tr(cfg, "desktop_off", sir),
                                    "whatsapp_cursor_send", success=False)
            result = await asyncio.to_thread(
                self.execution.whatsapp_press_send, sir, draft["body"])
            return self._result(result["reply"], result["action"],
                                success=result["success"],
                                data=result.get("data") or {})
        exec_on = execution_mode(cfg)
        desktop_ok = bool(cfg.get("privacy", {}).get("desktop_automation")
                          or cfg.get("privacy", {}).get("full_control"))
        if exec_on and self.execution and desktop_ok:
            m = re.match(r"browser search (.+?)( and open first result)?$",
                         raw, re.I)
            if m:
                result = await asyncio.to_thread(
                    self.execution.browser_search, m.group(1).strip(),
                    bool(m.group(2)), sir)
                return self._result(result["reply"], result["action"],
                                    success=result["success"],
                                    data=result.get("data") or {})
            m = re.match(r"type in (notepad|word)[:\s]+(.+)", raw, re.I)
            if m:
                save_m = re.search(r"\s+save as (.+)$", m.group(2), re.I)
                text_body = (m.group(2)[:save_m.start()].strip()
                             if save_m else m.group(2).strip())
                result = await asyncio.to_thread(
                    self.execution.type_in_app, m.group(1).lower(),
                    text_body, save_m.group(1).strip() if save_m else "", sir)
                return self._result(result["reply"], result["action"],
                                    success=result["success"],
                                    data=result.get("data") or {})
            m = re.match(r"open file (.+)$", raw, re.I)
            if m:
                result = await asyncio.to_thread(
                    self.execution.open_file, m.group(1).strip(), sir)
                return self._result(result["reply"], result["action"],
                                    success=result["success"],
                                    data=result.get("data") or {})

        # Go to site/app BY CURSOR + verify ("go to Gmail by using mouse")
        m = re.match(r"(?:go to|open|visit) (.+?)(?: by (?:using )?"
                     r"(?:the )?(?:mouse|cursor)| with (?:the )?(?:mouse|cursor)"
                     r"| cursor se| mouse se)$", low) or \
            (re.match(r"go to (.+?) by cursor$", low))
        if m and exec_on and self.execution and desktop_ok:
            target = m.group(1).strip()
            url = resolve_open_url(target) or (
                f"https://www.{target.replace(' ', '')}.com"
                if " " not in target else "")
            result = await asyncio.to_thread(
                self.execution.go_to, target, url, sir)
            return self._result(result["reply"], result["action"],
                                success=result["success"],
                                data=result.get("data") or {})
        if low in ("screen watch on", "screen watch off"):
            on = low.endswith("on")
            self.config_store.update({"screen": {"watch_enabled": on}})
            if self.screen:
                if on:
                    self.screen.start_watch()
                else:
                    self.screen.stop_watch()
            return self._result(
                f"Screen Watch {'ON' if on else 'OFF'}, {sir} — "
                "sab local hai, screen kahin nahi jati.", "screen_watch",
                data={"watch_enabled": on})

        # WhatsApp CALL via cursor (confirm before calling)
        if confirm and low in self._pending_drafts and \
                self._pending_drafts[low].get("kind") == "whatsapp_call":
            draft = self._pending_drafts.pop(low)
            result = await asyncio.to_thread(
                self.execution.whatsapp_press_call,
                draft["x"], draft["y"], draft["name"], sir)
            return self._result(result["reply"], result["action"],
                                success=result["success"],
                                data=result.get("data") or {})
        m = re.match(r"whatsapp (video )?call (.+)$", raw, re.I)
        if m and exec_on and self.execution and desktop_ok:
            name = m.group(2).strip()
            contact = resolve_contact(cfg, name)
            result = await asyncio.to_thread(
                self.execution.whatsapp_call, name, bool(m.group(1)), sir,
                (contact or {}).get("phone") or "")
            if result.get("needs_confirmation"):
                self._pending_drafts[low] = {
                    "kind": "whatsapp_call", "name": name,
                    "x": result["data"]["x"], "y": result["data"]["y"]}
            return self._result(
                result["reply"], result["action"],
                success=result["success"], data=result.get("data") or {},
                needs_confirmation=bool(result.get("needs_confirmation")))

        # Free local image generation / editing (no API key, no credits)
        if low == "generate video" or low.startswith("generate video "):
            return self._result(
                f"Video generation abhi nahi hai, {sir} — woh cloud service "
                "mangti hai aur aap ne free rakha hai. Tasveer (image) "
                "local free ban sakti hai: 'tasveer banao ...' bolein.",
                "video_generate", success=False)
        if low == "download image model":
            if not confirm:
                return self._result(
                    f"Free image model download karun, {sir}? ~2.5GB, ek "
                    "dafa, koi API key/credit nahi. CPU par tasveer "
                    "1-3 minute legi. Confirm karein.",
                    "image_download", success=False,
                    needs_confirmation=True)
            result = await asyncio.to_thread(self.images.download_model)
            return self._result(
                f"Image model ready, {sir}. 'Tasveer banao ...' bolein."
                if result["success"] else result["reason"],
                "image_download", success=result["success"], data=result)
        m = re.match(r"generate image (.+)$", raw, re.I)
        if m:
            result = await asyncio.to_thread(
                self.images.generate, m.group(1).strip())
            if result["success"]:
                platform_auto.open_external(
                    __import__("pathlib").Path(result["path"]).as_uri(), cfg)
                return self._result(
                    f"Tasveer tayyar, {sir}: {result['path']}",
                    "image_generate", data=result)
            return self._result(result["reason"], "image_generate",
                                success=False, data=result,
                                needs_confirmation=bool(
                                    result.get("needs_download")))
        m = re.match(r"edit image (.+)$", raw, re.I)
        if m:
            instruction = m.group(1).strip()
            basic = re.search(
                r"\b(grayscale|black and white|blur|sharpen|sepia|vintage|"
                r"crop|rotate|flip|watermark|caption)\b", instruction, re.I)
            if basic:
                action = basic.group(1).lower()
                result = await asyncio.to_thread(
                    self.images.basic_edit, action, None, instruction)
            else:
                result = await asyncio.to_thread(
                    self.images.ai_edit, instruction)
            if result["success"]:
                platform_auto.open_external(
                    __import__("pathlib").Path(result["path"]).as_uri(), cfg)
                return self._result(f"Edit ho gaya, {sir}: {result['path']}",
                                    "image_edit", data=result)
            return self._result(result["reason"], "image_edit",
                                success=False, data=result)

        # Screenshot / clipboard / window / brightness (v2.1.0 extras)
        if low in ("take screenshot", "screenshot", "capture screen"):
            if not self.desktop:
                return self._result(tr(cfg, "desktop_off", sir),
                                    "screenshot", success=False)
            from pathlib import Path as _P
            import time as _time
            folder = _P.home() / "Pictures" / "JARVIS"
            path = folder / f"screenshot-{int(_time.time())}.png"
            res = await asyncio.to_thread(self.desktop.save_screenshot, path)
            if res.get("success"):
                platform_auto.open_external(path.as_uri(), cfg)
                return self._result(
                    tr(cfg, "screenshot_saved", sir, path=str(path)),
                    "screenshot", data=res)
            return self._result(res.get("reason") or "Screenshot fail.",
                                "screenshot", success=False)
        if low in ("read clipboard", "clipboard parho"):
            text_clip = await asyncio.to_thread(platform_auto.read_clipboard)
            if not text_clip.strip():
                return self._result(tr(cfg, "clipboard_empty", sir), "clipboard")
            return self._result(text_clip.strip()[:600], "clipboard",
                                data={"clipboard": text_clip[:2000]})
        if low in ("copy selected", "copy this", "copy karo"):
            if self.desktop and desktop_ok:
                await asyncio.to_thread(self.desktop.hotkey, "ctrl", "c")
                return self._result(tr(cfg, "done", sir), "clipboard_copy")
            return self._result(tr(cfg, "desktop_off", sir),
                                "clipboard_copy", success=False)
        m = re.match(r"(minimize|maximize) window$", low) or \
            re.match(r"snap window (left|right)$", low)
        if m:
            if not (self.desktop and desktop_ok):
                return self._result(tr(cfg, "desktop_off", sir), "window",
                                    success=False)
            key = {"minimize": "down", "maximize": "up"}.get(
                m.group(1), m.group(1))
            await asyncio.to_thread(self.desktop.hotkey, "win", key)
            return self._result(tr(cfg, "done", sir), "window")
        m = re.match(r"(?:set )?brightness(?: to)? (\d{1,3})%?$", low)
        if m:
            res = await asyncio.to_thread(
                platform_auto.set_brightness, int(m.group(1)), cfg)
            return self._result(
                f"Brightness {m.group(1)}%, {sir}." if res["success"]
                else res["reason"], "brightness",
                success=res["success"], data=res)

        # ---- v2.0.8: confirmed drafts (email / WhatsApp) ----------------
        # Confirmation resends the same command with confirm=True; execute
        # the stored draft exactly as shown (never regenerate silently).
        if confirm and low in self._pending_drafts:
            draft = self._pending_drafts[low]
            if draft["kind"] == "email_reply":
                result = await asyncio.to_thread(
                    self.email.send, draft["to"], draft["subject"], draft["body"])
                if result["success"]:
                    self._pending_drafts.pop(low, None)
                    return self._result(
                        f"Reply sent to {draft['name']} ({draft['to']}), {sir}.",
                        "email_reply_send", data=result)
                return self._result(result["reason"], "email_reply_send",
                                    success=False, data=result)
            if draft["kind"] == "whatsapp_reply":
                url = whatsapp_url(draft["phone"], draft["body"])
                res = platform_auto.open_external(url, cfg)
                if res["success"]:
                    self._pending_drafts.pop(low, None)
                return self._result(
                    f"WhatsApp chat with {draft['name']} is open with your reply "
                    f"ready, {sir} — press send in WhatsApp to deliver it. "
                    "I have not sent it myself." if res["success"] else res["reason"],
                    "whatsapp_reply_open", success=res["success"],
                    data={"url": url, **res})

        # ---- SEO audit by voice ------------------------------------------
        m = re.match(r"(?:seo audit|audit seo|check seo|seo report|audit)"
                     r"(?: of| for)?\s+(\S+.*)$", low)
        if m and ("seo" in low or "." in m.group(1)):
            target = m.group(1).strip()
            self.hub.publish("log", {"level": "info",
                                     "message": f"SEO audit: {target}"})
            report = await fetch_and_audit(target)
            if not report.get("success"):
                return self._result(report["reason"], "seo_audit", success=False)
            path = save_content("seo-audit", f"SEO audit {target}",
                                audit_markdown(report))
            issues = report["issues"][:3]
            top = (" Top fixes: " + "; ".join(
                f"{c['name']} ({c['detail']})" for c in issues) + "."
                   if issues else " No basic issues found — excellent.")
            return self._result(
                f"SEO audit complete, {sir}: {report['url']} scores "
                f"{report['score']} out of 100.{top} "
                f"Full report saved: {path}",
                "seo_audit", data={"score": report["score"], "path": str(path),
                                   "issues": [c["name"] for c in report["issues"]]})

        # ---- Content / keywords by voice ---------------------------------
        m = re.match(r"(?:keyword ideas|keywords|keyword research|"
                     r"suggest keywords)(?: for| about| on)?\s+(.+)$", raw, re.I)
        content_kind, content_topic = None, ""
        if m:
            content_kind, content_topic = "keywords", m.group(1).strip()
        else:
            m = re.match(
                r"(?:write|create|generate|make)\s+(?:me\s+)?(?:an?\s+)?"
                r"(blog post|blog|article|social post|facebook post|"
                r"instagram post|ad copy|advertisement|ad|youtube script|"
                r"video script|script|content|seo title|meta description)"
                r"(?:\s+(?:about|on|for)\s+|\s*:\s*)(.+)$", raw, re.I)
            if m:
                kind_map = {"blog post": "blog", "blog": "blog",
                            "article": "article", "social post": "social",
                            "facebook post": "social", "instagram post": "social",
                            "ad copy": "ad", "advertisement": "ad", "ad": "ad",
                            "youtube script": "script", "video script": "script",
                            "script": "script", "content": "article",
                            "seo title": "seo_meta", "meta description": "seo_meta"}
                content_kind = kind_map[m.group(1).lower()]
                content_topic = re.sub(
                    r"\s+for (my|the) (website|site|college|institute|channel)$",
                    "", m.group(2).strip(), flags=re.I)
        if content_kind and content_topic:
            result = await generate_content(self.ollama, content_kind,
                                            content_topic)
            if not result["success"]:
                return self._result(result["reason"], "content", success=False)
            title = f"{content_kind.title()} - {content_topic}"
            path = save_content(content_kind, title, result["body"])
            self.db.create("notes", {"title": title,
                                     "content": result["body"][:4000]})
            preview = result["body"][:700].strip()
            return self._result(
                f"Done, {sir} — saved to {path}. Here it is:\n\n{preview}"
                + ("\n\n…(full text in the saved file)" 
                   if len(result["body"]) > 700 else ""),
                "content", data={"path": str(path), "kind": content_kind,
                                 "topic": content_topic})

        # ---- WhatsApp: read visible chats (honest screen route) ----------
        if re.match(r"(read|check|show|open and read)( my| the)? whatsapp"
                    r"( messages| chats)?$", low) or \
                low in ("any whatsapp messages", "what's on whatsapp",
                        "whats on whatsapp", "read whatsapp"):
            res = platform_auto.open_external("https://web.whatsapp.com", cfg)
            if not res["success"]:
                return self._result(res["reason"], "whatsapp_read",
                                    success=False, data=res)
            limit_note = ("WhatsApp has no desktop API, Sir, so I read it from "
                          "your screen — only chats visible right now, nothing "
                          "hidden or deleted.")
            if not self.screen:
                return self._result(
                    f"WhatsApp Web is open, {sir}. {limit_note} Screen reading "
                    "isn't available in this build, so I can't summarise it yet.",
                    "whatsapp_read", success=False)
            await asyncio.sleep(self.whatsapp_wait_s)
            result = await self.screen.describe(
                "This is WhatsApp. Summarise the visible chats: who messaged, "
                "unread counts if shown, and the last message of each visible "
                "chat. Only report what is actually visible; say so if the "
                "login QR code is showing instead.")
            if result.get("success"):
                return self._result(
                    f"{limit_note}\n\n{result['reply']}", "whatsapp_read",
                    data=result)
            return self._result(
                f"WhatsApp Web is open, {sir}, but I couldn't read the screen: "
                f"{result.get('reason', '')} {limit_note} If a QR code is "
                "showing, scan it once with your phone, then ask again.",
                "whatsapp_read", success=False, data=result)

        # ---- WhatsApp: draft a reply (user presses send) -----------------
        m = re.match(r"(?:draft (?:a )?reply to|reply to) "
                     r"((?:(?!\bemail\b|\bsaying\b).)+?) on whatsapp"
                     r"(?:\s+(saying|agreeing|declining|thanking|that|:)\s*(.*))?$",
                     raw, re.I) or \
            re.match(r"draft (?:a )?whatsapp reply to (.+?)"
                     r"(?:\s+(saying|agreeing|declining|thanking|that|:)\s*(.*))?$",
                     raw, re.I)
        if m:
            target_raw = m.group(1).strip()
            instruction = self._draft_instruction(m.group(2) or "saying",
                                                  m.group(3) or "")
            contact = resolve_contact(cfg, target_raw)
            if not contact or not contact.get("phone"):
                return self._result(
                    f"I don't have a phone number for '{target_raw}', {sir}. "
                    "Add them in Settings, Accounts, Contacts — then I'll "
                    "prepare WhatsApp replies for them.",
                    "whatsapp_draft", success=False)
            name = contact.get("name") or target_raw
            body = await self._ai_text(
                "Write a short, natural WhatsApp reply only — no subject, no "
                "explanation. Friendly, professional, ready to send.",
                f"Reply to {name}. Instruction: {instruction or 'Reply politely.'}",
                num_predict=160)
            if not body:
                body = instruction or "Thank you for your message. I will get back to you shortly."
            self.db.create("notes", {"title": f"WhatsApp draft to {name}",
                                     "content": body})
            self._pending_drafts[low] = {"kind": "whatsapp_reply",
                                         "name": name,
                                         "phone": contact["phone"],
                                         "body": body}
            return self._result(
                f"Draft reply to {name} on WhatsApp, {sir}:\n\n\"{body}\"\n\n"
                "Shall I open the chat with this ready? You'll press send "
                "yourself — I never send WhatsApp messages on my own. "
                "Confirm, or say it again with changes.",
                "whatsapp_draft", success=False,
                data={"draft": body, "to": name}, needs_confirmation=True)

        # ---- Email: draft a reply (confirm before sending) ---------------
        m = re.match(r"(?:draft (?:a )?reply to|reply to) (?:the )?"
                     r"(latest|last) email"
                     r"(?:\s+(saying|agreeing|declining|thanking|that|:)\s*(.*))?$",
                     raw, re.I)
        email_target, email_instruction = None, ""
        if m:
            email_target = "latest"
            email_instruction = self._draft_instruction(
                m.group(2) or "saying", m.group(3) or "")
        else:
            m = re.match(r"(?:draft (?:a )?reply to|reply to) (.+?)"
                         r"(?:'s)? email"
                         r"(?:\s+(saying|agreeing|declining|thanking|that|:)\s*(.*))?$",
                         raw, re.I) or \
                re.match(r"draft (?:a )?reply to (.+?)"
                         r"\s+(saying|agreeing|declining|thanking|that|:)\s*(.*)$",
                         raw, re.I)
            if m:
                email_target = m.group(1).strip()
                email_instruction = self._draft_instruction(
                    m.group(2) or "saying", m.group(3) or "")
        if email_target:
            result = await asyncio.to_thread(self.email.fetch_latest, 10)
            if not result["success"]:
                return self._result(result["reason"], "email_draft_reply",
                                    success=False, data=result)
            msgs = result["messages"]
            original = None
            if msgs and email_target == "latest":
                original = msgs[0]
            elif msgs:
                t = email_target.lower()
                original = next(
                    (x for x in msgs
                     if t in (x.get("from") or "").lower()
                     or t in (x.get("from_address") or "").lower()
                     or (x.get("from") or "").lower().split(" ")[0] == t),
                    None)
            if original:
                to_addr = original.get("from_address") or ""
                name = original.get("from") or email_target
                subject = original.get("subject") or "your email"
                if not subject.lower().startswith("re:"):
                    subject = "Re: " + subject
                context = (f"Original email from {name} <{to_addr}>, "
                           f"subject '{original.get('subject')}':\n"
                           f"{original.get('body') or original.get('snippet') or ''}")
            else:
                contact = resolve_contact(cfg, email_target)
                if not contact or not contact.get("email"):
                    senders = ", ".join(sorted({x.get("from") or "?"
                                                for x in msgs})) or "none"
                    return self._result(
                        f"I couldn't find a recent email from '{email_target}', "
                        f"{sir}. Recent senders: {senders}. Add the person in "
                        "Settings, Accounts, Contacts, or say 'draft a reply "
                        "to the latest email'.",
                        "email_draft_reply", success=False)
                to_addr, name = contact["email"], contact.get("name") or email_target
                subject, context = "Re: your email", f"Replying to {name}."
            body = await self._ai_text(
                "Draft a professional email reply body only — greeting, clear "
                "answer, polite closing with the sender's name placeholder "
                "removed. Ready to send, no explanation.",
                f"{context}\n\nInstruction: {email_instruction or 'Reply politely and helpfully.'}")
            if not body:
                body = (f"Dear {name},\n\nThank you for your email. "
                        f"{email_instruction or 'I will get back to you shortly.'}\n\n"
                        "Best regards")
            self.db.create("notes", {"title": f"Email reply draft to {name}",
                                     "content": f"To: {to_addr}\nSubject: {subject}\n\n{body}"})
            self._pending_drafts[low] = {"kind": "email_reply", "name": name,
                                         "to": to_addr, "subject": subject,
                                         "body": body}
            return self._result(
                f"Draft reply to {name} ({to_addr}), {sir} — "
                f"subject \"{subject}\":\n\n{body}\n\n"
                "Shall I send this? Sending always needs your confirmation. "
                "Confirm to send, or say the command again with changes to redraft.",
                "email_draft_reply", success=False,
                data={"draft": body, "to": to_addr, "subject": subject},
                needs_confirmation=True)

        m = re.match(r"draft (an )?email to (.+?) (?:about|saying|that) (.+)", raw, re.I)
        if m:
            target_raw, topic = m.group(2), m.group(3).strip()
            status = await self.ollama.status()
            body = topic
            if status["available"] and status.get("model_present"):
                ai = await self.ollama.chat([
                    {"role": "system", "content":
                     "Draft a short, professional email body only (no subject line). "
                     "Polite, clear, ready to send."},
                    {"role": "user", "content": f"To: {target_raw}. About: {topic}"}])
                if ai["success"] and ai["reply"]:
                    body = ai["reply"]
            self.db.create("notes", {"title": f"Email draft to {target_raw}",
                                     "content": body})
            return self._result(
                f"Draft ready, {sir} (saved in notes):\n{body}\n\n"
                f"Say 'email {target_raw} saying …' when you want me to send it — "
                "I'll always confirm before sending.",
                "email_draft", data={"draft": body, "to": target_raw})

        # Play a specific video/song (deterministic, no LLM wait)
        m = re.match(r"(?:play|watch) (.+?)(?: on (youtube|spotify))?$", raw, re.I)
        if m and m.group(1).strip().lower() not in ("music", "pause", "play", "play pause", "it", "that", "next", "previous"):
            query = m.group(1).strip()
            platform = (m.group(2) or "youtube").lower()
            if platform == "spotify":
                url = f"https://open.spotify.com/search/{quote(query)}"
                res = platform_auto.open_external(url, cfg)
                return self._result(
                    f"Opening Spotify search for '{query}', {sir} — tap the track to play it."
                    if res["success"] else res["reason"],
                    "play_spotify", success=res["success"], data={"url": url, **res})
            if exec_on and self.execution and desktop_ok:
                result = await asyncio.to_thread(
                    self.execution.youtube_play, query, sir)
                if result["success"]:
                    return self._result(result["reply"], result["action"],
                                        data=result.get("data") or {})
                self.hub.publish("log", {"level": "warn", "message":
                    "YouTube cursor click fail — direct video khol raha hoon"})
            url = await self._youtube_top_video(query)
            res = platform_auto.open_external(url, cfg)
            return self._result(
                f"Playing '{query}' on YouTube, {sir}." if res["success"] else res["reason"],
                "play_youtube", success=res["success"], data={"url": url, **res})


        # Media / volume
        media_map = {"play": "media_play_pause", "pause": "media_play_pause", "resume": "media_play_pause",
                     "next": "media_next", "next song": "media_next", "next track": "media_next", "skip": "media_next",
                     "previous": "media_prev", "prev": "media_prev", "previous song": "media_prev",
                     "previous track": "media_prev", "play pause": "media_play_pause"}
        if low in media_map or low in ("play music", "pause music", "stop music", "pause the music", "play the music", "stop the music"):
            key = "media_stop" if low.startswith("stop") else media_map.get(low.replace(" the music", "").replace(" music", ""), "media_play_pause")
            res = platform_auto.send_media_key(key, cfg)
            return self._result("Done, " + sir + "." if res["success"] else res["reason"],
                                "media", success=res["success"], data=res)
        m = re.match(r"(volume (up|down)|turn (up|down) the volume|increase volume|decrease volume|mute|unmute)$", low)
        if m:
            action = "volume_mute" if "mute" in low else (
                "volume_up" if ("up" in low or "increase" in low) else "volume_down")
            res = platform_auto.send_media_key(action, cfg)
            return self._result("Done, " + sir + "." if res["success"] else res["reason"],
                                "volume", success=res["success"], data=res)
        m = re.match(r"(set )?volume( to)? (\d{1,3})(\s*%|\s*percent)?$", low)
        if m:
            res = platform_auto.set_volume(int(m.group(3)), cfg)  # group 3 = number
            return self._result(f"Volume set to {m.group(3)}%, {sir}." if res["success"] else res["reason"],
                                "volume", success=res["success"], data=res)

        # Time / date / battery / status
        if re.search(r"\b(what time|time is it|current time)\b", low):
            now = datetime.now().astimezone()
            return self._result(f"It is {now.strftime('%I:%M %p').lstrip('0')}, {sir}.", "time",
                                data={"time": now.isoformat()})
        if re.search(r"\b(what('s| is) (the )?date|today'?s date|what day|tell me the date)\b", low):
            now = datetime.now().astimezone()
            return self._result(f"Today is {now.strftime('%A, %B %d, %Y')}, {sir}.", "date",
                                data={"date": now.date().isoformat()})
        if "battery" in low:
            batt = telemetry()["battery"]
            if batt is None:
                return self._result(f"No battery detected on this system, {sir}.", "battery", data={"battery": None})
            plugged = " and charging" if batt["plugged"] else ""
            return self._result(f"Battery is at {batt['percent']:.0f}%{plugged}, {sir}.", "battery", data={"battery": batt})
        if re.search(r"\b(system status|status report|how is the system|cpu|memory usage|ram usage)\b", low):
            t = telemetry()
            reply = (f"CPU at {t['cpu_percent']:.0f}%, memory at {t['memory']['percent']:.0f}% "
                     f"({t['memory']['used'] / 1e9:.1f} of {t['memory']['total'] / 1e9:.1f} GB), {sir}.")
            if t["disk"]:
                reply += f" Disk {t['disk']['percent']:.0f}% full."
            return self._result(reply, "system_status", data={"telemetry": t})

        # Memory: remember / recall / forget
        m = re.match(r"remember( that)? (.+)", raw, re.I)
        if m:
            item = self.db.create("memories", {"content": m.group(2).strip(), "category": "general", "pinned": 0})
            return self._result(f"Noted, {sir}. I'll remember that.", "remember", data={"memory": item})
        m = re.match(r"(what do you remember( about)?|recall|do you remember)( .+)?", low)
        if m and ("remember" in low or low.startswith("recall")):
            query = re.sub(r"^about\s+","",(m.group(3) or "").strip())
            items = self.db.list("memories", search=query or None, limit=10)
            if not items:
                return self._result(f"I have nothing stored about that yet, {sir}.", "recall", data={"memories": []})
            listing = "; ".join(i["content"] for i in items)
            return self._result(f"Here's what I recall, {sir}: {listing}", "recall", data={"memories": items})
        m = re.match(r"forget( about)? (.+)", low)
        if m:
            items = self.db.list("memories", search=m.group(2).strip(), limit=50)
            if items and not confirm:
                return self._result(
                    f"Shall I permanently delete {len(items)} memor{'y' if len(items) == 1 else 'ies'} "
                    f"matching '{m.group(2).strip()}', {sir}? Please confirm.",
                    "forget", success=False, data={"matched": len(items)},
                    needs_confirmation=True)
            for i in items:
                self.db.delete("memories", i["id"])
            return self._result(f"Forgotten, {sir}." if items else f"Nothing matched, {sir}.",
                                "forget", data={"deleted": len(items)})

        # Notes / todos
        m = re.match(r"(take a note|note|write down)[:\s]+(.+)", raw, re.I)
        if m:
            item = self.db.create("notes", {"title": "", "content": m.group(2).strip()})
            return self._result(f"Note saved, {sir}.", "note", data={"note": item})
        m = re.match(r"add (.+?) to (my )?(to-?do|task)s?( list)?$", raw, re.I)
        if m:
            item = self.db.create("todos", {"text": m.group(1).strip()})
            return self._result(f"Added to your to-do list, {sir}.", "todo", data={"todo": item})
        m = re.match(r"add (to )?(my )?(to-?do|task)s?( list)?[:\s]+(.+)", raw, re.I)
        if m:
            item = self.db.create("todos", {"text": m.group(5).strip()})
            return self._result(f"Added to your to-do list, {sir}.", "todo", data={"todo": item})

        # Reminders / timers
        if low.startswith("remind me"):
            parsed = parse_reminder(raw)
            if parsed:
                due, what = parsed
                item = self.db.create("reminders", {"text": what, "due_at": due.isoformat(), "done": 0})
                return self._result(f"I'll remind you to {what}, {sir}.", "reminder", data={"reminder": item})
            return self._result(f"I couldn't parse that reminder, {sir}. Try 'remind me in 10 minutes to …'.",
                                "reminder", success=False)
        m = re.match(r"(set a )?timer( for)? (\d+(?:\.\d+)?)\s*(second|minute|hour)s?( called (.+))?$", low)
        if m:
            amount, unit = float(m.group(3)), m.group(4)
            seconds = amount * {"second": 1, "minute": 60, "hour": 3600}[unit]
            ends = datetime.now(timezone.utc) + timedelta(seconds=seconds)
            item = self.db.create("timers", {"label": (m.group(6) or "Timer").strip(),
                                             "ends_at": ends.isoformat(), "duration_seconds": seconds, "done": 0})
            return self._result(f"Timer set for {_fmt_num(amount)} {unit}{'s' if amount != 1 else ''}, {sir}.",
                                "timer", data={"timer": item})

        # Weather
        m = re.match(r"(what('s| is) the )?weather( like)?( in| at)? ?(.*)$", low)
        if m:
            place = (m.group(5) or "").strip() or None
            w = await self.weather.current(location=place)
            if not w.get("success"):
                return self._result(w.get("reason", "Weather unavailable."), "weather", success=False, data=w)
            unit = "°F" if w.get("units") == "imperial" else "°C"
            cached = " (cached)" if w.get("cached") else ""
            return self._result(
                f"{w.get('location') or 'Local'}: {w.get('condition')}, {_fmt_num(w['temperature']) if w.get('temperature') is not None else '—'}{unit}, "
                f"humidity {w.get('humidity')}%, wind {w.get('wind_speed')}, {sir}.{cached}",
                "weather", data={"weather": w})

        # Unit conversion
        m = re.search(r"convert (-?\d+(?:\.\d+)?)\s*([a-z]+) (to|in) ([a-z]+)", low) or \
            re.search(r"(-?\d+(?:\.\d+)?)\s*([a-z]+) (to|in) ([a-z]+)$", low)
        if m:
            try:
                value = convert_units(float(m.group(1)), m.group(2), m.group(4))
                return self._result(f"{m.group(1)} {m.group(2)} is {_fmt_num(value)} {m.group(4)}, {sir}.",
                                    "convert", data={"value": value})
            except ValueError as exc:
                return self._result(f"I can't convert that, {sir}: {exc}.", "convert", success=False)

        # Calculator
        m = re.match(r"(calculate|compute|what is|what's|solve) (.+)", low)
        expr_candidate = m.group(2) if m else (low if re.fullmatch(r"[\d\s\.\+\-\*/\(\)%\^]+", low) and re.search(r"\d\s*[\+\-\*/\^%]", low) else None)
        if expr_candidate and re.search(r"\d", expr_candidate):
            try:
                value = safe_eval(expr_candidate)
                return self._result(f"That is {_fmt_num(value)}, {sir}.", "calculate", data={"value": value})
            except (ValueError, ZeroDivisionError, OverflowError):
                if m:
                    return self._result(f"I couldn't calculate that safely, {sir}.", "calculate", success=False)

        # ---- Email / message / call -------------------------------------
        if re.match(r"(read|check|show|any|do i have)( my| the)? (new )?(emails?|inbox|mail)\b", low) or \
                low in ("emails", "inbox", "my emails", "check email", "read email"):
            result = await asyncio.to_thread(self.email.fetch_latest, 5)
            if not result["success"]:
                return self._result(result["reason"], "email_read", success=False, data=result)
            msgs = result["messages"]
            if not msgs:
                return self._result(f"Your inbox is empty, {sir}.", "email_read", data={"messages": []})
            listing = "\n".join(
                f"{i}. From {m['from']}: {m['subject']}" + (f" — {m['snippet']}" if m["snippet"] else "")
                for i, m in enumerate(msgs, 1))
            reply = f"You have {len(msgs)} recent emails, {sir}:\n{listing}"
            status = await self.ollama.status()
            if status["available"] and status.get("model_present"):
                ai = await self.ollama.chat([
                    {"role": "system", "content":
                     f"You are J.A.R.V.I.S. Summarise these emails for {sir} in 2-3 short spoken sentences, "
                     "most important first. Do not invent details."},
                    {"role": "user", "content": listing}])
                if ai["success"] and ai["reply"]:
                    reply = ai["reply"] + "\n\n" + listing
            return self._result(reply, "email_read", data={"messages": msgs})

        def _resolve_target(target: str):
            target = target.strip(" .,")
            if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", target):
                return {"name": target, "email": target, "phone": ""}
            contact = resolve_contact(cfg, target)
            if contact:
                return contact
            digits = normalize_phone(target)
            if len(digits) >= 10 and re.fullmatch(r"[+\d][\d\s\-()]*", target):
                return {"name": target, "email": "", "phone": target}
            return None

        # Send email (confirmation-gated)
        m = re.match(r"(?:send )?(?:an )?email (?:to )?(.+?)\s+(?:saying|that|:)\s+(.+)", raw, re.I) or \
            re.match(r"send (?:an )?email to (.+?)\s+subject\s+(.+?)\s+(?:body|saying|:)\s+(.+)", raw, re.I)
        if m:
            if len(m.groups()) == 3:
                target_raw, subject, body = m.group(1), m.group(2).strip(), m.group(3).strip()
            else:
                target_raw, body = m.group(1), m.group(2).strip()
                subject = "Message from " + str(cfg.get("user", {}).get("name") or "JARVIS")
            contact = _resolve_target(target_raw)
            if not contact or not contact.get("email"):
                return self._result(
                    f"I don't have an email address for '{target_raw.strip()}', {sir}. "
                    "Add them in Settings, Accounts, Contacts — or give me the full address.",
                    "email_send", success=False)
            if not self.email.configured():
                return self._result(
                    f"Connect your email in Settings, Accounts first, {sir} — "
                    "Gmail needs an app password (myaccount.google.com/apppasswords).",
                    "email_send", success=False)
            if not confirm:
                return self._result(
                    f"Shall I email {contact.get('name') or contact['email']} ({contact['email']}) "
                    f"saying: \"{body}\"? Please confirm.",
                    "email_send", success=False,
                    data={"to": contact["email"], "subject": subject, "body": body},
                    needs_confirmation=True)
            result = await asyncio.to_thread(self.email.send, contact["email"], subject, body)
            return self._result(
                f"Email sent to {contact.get('name') or contact['email']}, {sir}." if result["success"]
                else result["reason"],
                "email_send", success=result["success"], data=result)

        # WhatsApp message / generic message
        m = re.match(r"(?:message|whatsapp|text) (.+?) on whatsapp (?:saying|that|:)\s+(.+)", raw, re.I) or \
            re.match(r"whatsapp (.+?) (?:saying|that|:)\s+(.+)", raw, re.I) or \
            re.match(r"message (.+?) (?:saying|that|:)\s+(.+)", raw, re.I)
        if m:
            target_raw, body = m.group(1), m.group(2).strip()
            contact = _resolve_target(target_raw)
            # Execution Mode: cursor does it in WhatsApp itself — open
            # chat, type, STOP before send, confirm, then press send.
            # Contact/phone not required (chat found by name on screen).
            if exec_on and self.execution and desktop_ok:
                name = (contact or {}).get("name") or target_raw.strip()
                phone = (contact or {}).get("phone") or ""
                result = await asyncio.to_thread(
                    self.execution.whatsapp_type_draft, name, body, sir, phone)
                if result.get("needs_confirmation"):
                    self._pending_drafts[low] = {
                        "kind": "whatsapp_cursor", "name": name, "body": body}
                return self._result(
                    result["reply"], result["action"],
                    success=result["success"],
                    data=result.get("data") or {},
                    needs_confirmation=bool(result.get("needs_confirmation")))
            if not contact:
                return self._result(
                    f"I don't have '{target_raw.strip()}' in your contacts, {sir}. "
                    "Add them in Settings, Accounts, Contacts with their phone number.",
                    "whatsapp_message", success=False)
            if contact.get("phone"):
                url = whatsapp_url(contact["phone"], body)
                res = platform_auto.open_external(url, cfg)
                name = contact.get("name") or target_raw.strip()
                return self._result(
                    f"I've opened your WhatsApp chat with {name}, {sir}, with the message ready — "
                    "press send in WhatsApp to deliver it." if res["success"] else res["reason"],
                    "whatsapp_message", success=res["success"], data={"url": url, **res})
            if contact.get("email"):
                return self._result(
                    f"{contact.get('name')} has no phone number saved, {sir} — shall I email them instead? "
                    f"Say: email {contact.get('name')} saying {body}",
                    "whatsapp_message", success=False)
            return self._result(f"No phone number saved for {contact.get('name')}, {sir}.",
                                "whatsapp_message", success=False)

        # Call (opens call screen; JARVIS cannot place calls itself)
        m = re.match(r"(?:call|phone|ring) (.+?)(?: on whatsapp)?$", raw, re.I)
        if m and not re.search(r"\b(call me|call it|called)\b", low):
            target_raw = m.group(1)
            contact = _resolve_target(target_raw)
            if not contact or not contact.get("phone"):
                return self._result(
                    f"I don't have a phone number for '{target_raw.strip()}', {sir}. "
                    "Add them in Settings, Accounts, Contacts.",
                    "call", success=False)
            pref = str(cfg.get("accounts", {}).get("call_preference") or "whatsapp").lower()
            if "whatsapp" in low or pref != "tel":
                name = contact.get("name") or target_raw.strip()
                # Best-effort one-step: WhatsApp desktop call deep link.
                # If the installed WhatsApp ignores it, fall back to the chat.
                url = f"whatsapp://call?phone={normalize_phone(contact['phone'])}"
                res = platform_auto.open_external(url, cfg)
                if not res["success"]:
                    url = whatsapp_url(contact["phone"])
                    res = platform_auto.open_external(url, cfg)
                return self._result(
                    f"Calling {name} on WhatsApp, {sir}. If it only opened the chat, tap the call icon — "
                    "I can't place phone-network calls myself without a calling service." if res["success"]
                    else res["reason"],
                    "call", success=res["success"], data={"url": url, **res})
            url = "tel:+" + normalize_phone(contact["phone"])
            res = platform_auto.open_external(url, cfg)
            return self._result(
                f"Opening the dialler for {contact.get('name')}, {sir} — press call to ring them."
                if res["success"] else res["reason"],
                "call", success=res["success"], data={"url": url, **res})


        # Search web
        m = re.match(r"search( the web| google)?( for)? (.+)", raw, re.I)
        if m:
            query = m.group(3).strip()
            url = f"https://www.google.com/search?q={quote_plus(query)}"
            res = platform_auto.open_url(url, cfg)
            return self._result(f"Searching for '{query}', {sir}." if res["success"] else res["reason"],
                                "search_web", success=res["success"], data={"url": url, **res})

        # Close app (confirmation-gated: unsaved work)
        m = re.match(r"close (.+)", low)
        if m:
            target = m.group(1).strip()
            if not confirm:
                return self._result(
                    f"Shall I close {target}, {sir}? Save any unsaved work first — please confirm.",
                    "close_app", success=False, needs_confirmation=True)
            res = platform_auto.close_app(target, cfg)
            return self._result(f"Closing {target}, {sir}." if res["success"] else res["reason"],
                                "close_app", success=res["success"], data=res)

        # Open + do combos: "open notepad and type hello",
        # "open chrome and search cats", "open youtube and play lofi".
        combo = re.match(r"((?:open|launch|go to|visit) .+?) and "
                         r"((?:type|write|click|scroll|press|search|play|move|drag) .+)$",
                         raw, re.I)
        if combo:
            first = await self.handle(combo.group(1).strip(), confirm=confirm)
            if not first.get("success"):
                return first
            await asyncio.sleep(1.2)  # let the app/page appear
            second = await self.handle(combo.group(2).strip(), confirm=confirm)
            return self._result(
                first["reply"].rstrip(".") + ". " + second["reply"],
                "combo", success=bool(second.get("success")),
                data={"first": first.get("data") or {}, "second": second.get("data") or {}})

        # Open website / app — never dead-end on an allowlist refusal.
        m = re.match(r"(?:open|launch|go to|visit) (.+)", low)
        if m:
            target = m.group(1).strip()
            url = resolve_open_url(target)
            if url:
                res = platform_auto.open_url(url, cfg)
                return self._result(f"Opening {target}, {sir}." if res["success"] else res["reason"],
                                    "open_website", success=res["success"], data={"url": url, **res})
            app_key = target.replace("visual studio code", "vscode").replace("google chrome", "chrome") \
                            .replace("microsoft edge", "edge").replace("file explorer", "explorer")
            if app_key in platform_auto.APP_ALLOWLIST:
                res = platform_auto.launch_app(app_key, cfg)
                return self._result(f"Opening {app_key}, {sir}." if res["success"] else res["reason"],
                                    "open_app", success=res["success"], data=res)
            # Unknown: single token -> try www.<word>.com; phrase -> web search.
            clean = re.sub(r"\s+(website|site|page|app)$", "", target).strip()
            if re.fullmatch(r"[a-z0-9-]+", clean):
                url = f"https://www.{clean}.com"
                res = platform_auto.open_url(url, cfg)
                return self._result(f"Opening {clean}.com, {sir}." if res["success"] else res["reason"],
                                    "open_website", success=res["success"], data={"url": url, **res})
            url = f"https://www.google.com/search?q={quote_plus(clean)}"
            res = platform_auto.open_url(url, cfg)
            return self._result(f"Searching for '{clean}', {sir}." if res["success"] else res["reason"],
                                "search_web", success=res["success"], data={"url": url, **res})

        # Task-like requests mentioning the screen/mouse/computer must not
        # fall to plain chat (LLM would improvise a refusal). Guide instead.
        if re.search(r"\b(mouse|cursor|screen|desktop|keyboard)\b", low) and \
                re.search(r"\b(move|click|type|scroll|drag|press|control|use|"
                          r"open|close|show|read|look|watch|do)\b", low):
            desktop_on = bool(cfg.get("privacy", {}).get("desktop_automation"))
            hint = ("Try: 'move my mouse', 'click the [button name]', "
                    "'scroll down', 'type [text]', or 'what\'s on my screen'.")
            if not desktop_on:
                hint = ("First enable Settings, Privacy, Full control. " + hint)
            return self._result(
                f"I can work your mouse and screen directly, {sir} — "
                f"I just need the exact step. {hint}", "desktop_guide",
                success=False)

        # General execution agent: observe screen (OCR context) -> plan
        # ONE step with the brain (local free model; optional cloud only
        # if user enabled it) -> execute -> re-observe. Only hard limits:
        # confidential confirm, passwords/OTP/payment never, stop anytime.
        if exec_on and self.execution and desktop_ok and re.search(
                r"\b(karo|kar do|on screen|screen par|in chrome|"
                r"in whatsapp|in notepad|in gmail|using (the )?cursor|"
                r"khud|do it|perform)\b", low):
            result = await self._general_agent(raw, cfg, sir)
            if result is not None:
                return result

        # Garbled transcript that matched nothing: one fast LLM correction
        # pass; only apply if it maps to a known command intent.
        if not looks_like_command(raw):
            status0 = await self.ollama.status()
            if status0["available"] and status0.get("model_present"):
                fix = await self.ollama.chat([
                    {"role": "system", "content":
                     "Rewrite the user's possibly misheard voice command as the most "
                     "likely intended command or question. Output ONLY the corrected "
                     "text, nothing else. If unsure, output the original."},
                    {"role": "user", "content": raw}])
                candidate = (fix.get("reply") or "").strip().strip('"')
                if candidate and candidate.lower() != raw.lower() and looks_like_command(candidate):
                    self.hub.publish("log", {"level": "info",
                                             "message": f'Heard: "{raw}" -> Understood: "{candidate}"'})
                    return await self.handle(candidate, confirm=confirm)

        # Unknown -> Ollama if available, else graceful message.
        status = await self.ollama.status()
        if (status["available"] and status.get("model_present")) or \
                cloud_provider(cfg) != "local":
            system = build_system_prompt(cfg, detail=detail_requested)
            result = await self._brain_chat(
                cfg, [{"role": "system", "content": system},
                      {"role": "user", "content": raw}],
                num_predict=500 if detail_requested else 80)
            if result["success"] and result["reply"]:
                return self._result(
                    concise_reply(result["reply"], cfg, detail=detail_requested),
                    "ai_chat", data={"model": status["default_model"]})
            return self._result(result.get("error", "The AI model didn't respond, Sir."), "ai_chat", success=False)
        if status["available"]:
            return self._result(
                f"My AI model isn't downloaded yet, {sir}. Open Settings, AI, and click "
                "Download model — one time only. App and system commands work meanwhile.",
                "ai_setup_needed", success=False, data={"ollama": status})
        return self._result(
            f"My AI engine isn't installed yet, {sir}. Open Settings, AI, and I'll set it up. "
            "App and system commands work meanwhile — try 'open Chrome' or 'help'.",
            "ai_setup_needed", success=False, data={"ollama": status})
