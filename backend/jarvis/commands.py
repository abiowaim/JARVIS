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
from .correction import correct_transcript, looks_like_command
from .state import telemetry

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
    "I can open apps and websites, search the web, control media and volume, tell the time, date, "
    "battery and system status, remember and recall facts, take notes, set reminders and timers, "
    "manage to-dos, report the weather, calculate, convert units, toggle camera/microphone, "
    "read and send email, open WhatsApp chats, open call screens, play chess against a bot, "
    "set up meetings, research topics into notes, read your screen, and teach lectures. "
    "Try: 'open chrome', 'read my emails', 'message Ahmed on WhatsApp saying I am coming', 'call Ahmed'."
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
                 agent=None, screen=None, desktop=None):
        self.db, self.config_store, self.hub = db, config_store, hub
        self.ollama, self.weather, self.logger = ollama, weather, logger
        self.email = email_service or EmailService(config_store)
        self.agent = agent
        self.screen = screen
        self.desktop = desktop

    def _result(self, reply, action="none", success=True, data=None, **extra):
        return {"reply": reply, "action": action, "success": success, "data": data or {}, **extra}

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

    def _desktop_command(self, raw: str, low: str, sir: str) -> dict:
        """Synchronous desktop action (run in thread). Logs every step."""
        d = self.desktop
        try:
            m = re.match(r"scroll (down|up)(?: (\d+))?$", low)
            if m:
                clicks = int(m.group(2) or 5)
                d.scroll(-clicks if m.group(1) == "down" else clicks)
                return {"reply": f"Scrolled {m.group(1)}, {sir}.", "success": True}
            m = re.match(r"type (.+)$", raw, re.I)
            if m:
                text = m.group(1).strip(" \"'")
                if re.search(r"password|otp|one[- ]time code", text, re.I):
                    return {"reply": f"I never type passwords or OTPs, {sir} — "
                                     "please enter that yourself.", "success": False}
                d.type_text(text)
                return {"reply": f"Typed it, {sir}.", "success": True}
            m = re.match(r"press (.+)$", low)
            if m:
                keys = [k.strip() for k in re.split(r"\+| and ", m.group(1)) if k.strip()]
                if len(keys) > 1:
                    d.hotkey(*keys)
                else:
                    d.press(keys[0])
                return {"reply": f"Pressed {'+'.join(keys)}, {sir}.", "success": True}
            m = re.match(r"(double|right)[ -]?click (?:on )?(?:the )?(.+)$", low)
            kind = m.group(1) if m else "click"
            target = (m.group(2) if m else
                      re.match(r"click (?:on )?(?:the )?(.+?)(?: button| icon| link)?$", low).group(1)).strip()
            result = d.click_target(target,
                                    button="right" if kind == "right" else "left",
                                    clicks=2 if kind == "double" else 1)
            if isinstance(result, dict):
                if result.get("success"):
                    return {"reply": f"Clicked {target}, {sir}.", "success": True, "data": result}
                return {"reply": result.get("reply") or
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

    async def handle(self, text: str, confirm: bool = False) -> dict:
        raw = (text or "").strip()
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
        low = re.sub(r"^(please|can you|could you|would you|kindly)[,\s]+", "", low).strip(" .!?")
        raw = re.sub(r"^(please|can you|could you|would you|kindly)[,\s]+", "", raw, flags=re.I).strip()
        self.hub.publish("log", {"level": "info", "message": f"Command received: {raw[:200]}"})

        # Greetings / presence
        if low in ("are you there", "you there", "hello", "hi", "hey", "good morning",
                   "good afternoon", "good evening", "jarvis"):
            if "there" in low:
                return self._result(f"Always, {sir}. At your service.", "greeting")
            return self._result(f"Good day, {sir}. How may I assist?", "greeting")
        if low in ("help", "what can you do", "commands"):
            return self._result(HELP_TEXT, "help")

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
        # ---- Real desktop control: his mouse, his screen (v2.0.7) ----
        desktop_m = (
            re.match(r"click (?:on )?(?:the )?(.+?)(?: button| icon| link)?$", low)
            or re.match(r"(double|right)[ -]?click (?:on )?(?:the )?(.+)$", low)
            or re.match(r"type (.+)$", raw, re.I)
            or re.match(r"scroll (down|up)(?: (\d+))?$", low)
            or re.match(r"press (.+)$", low))
        if desktop_m and not low.startswith("clickbait"):
            if not cfg.get("privacy", {}).get("desktop_automation"):
                return self._result(
                    f"Desktop control is off, {sir}. Turn on Full control in "
                    "Settings, Privacy, and I'll use your mouse and screen.",
                    "desktop", success=False)
            if not self.desktop:
                return self._result(f"Desktop control isn't available in this build, {sir}.",
                                    "desktop", success=False)
            import asyncio as _asyncio
            result = await _asyncio.to_thread(self._desktop_command, raw, low, sir)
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
        if status["available"] and status.get("model_present"):
            system = cfg.get("ai", {}).get("system_prompt") or (
                f"You are J.A.R.V.I.S., a calm, professional desktop assistant. "
                f"Address the user as '{sir}'. Answer in 1-3 short sentences.")
            result = await self.ollama.chat(
                [{"role": "system", "content": system}, {"role": "user", "content": raw}])
            if result["success"] and result["reply"]:
                return self._result(result["reply"], "ai_chat", data={"model": status["default_model"]})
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
