"""Task agent (v2.0.6): multi-step tasks JARVIS actually performs —
chess vs bot, meeting setup, research-to-note, draft email.
Normal tasks execute without asking; confidential/sensitive actions
(sending, deleting, passwords, payment, external sharing) always confirm.
"""
from __future__ import annotations

import re
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote, quote_plus

import chess

from . import platform_auto
from .accounts import resolve_contact
from .browser_agent import BrowserAgent
from .chess_engine import choose_move, describe_move

WEEKDAYS = {"monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
            "friday": 4, "saturday": 5, "sunday": 6}


def parse_meeting(text: str, now: datetime | None = None) -> dict | None:
    """'setup meeting with Ahmed tomorrow at 5pm about admissions' ->
    {who, when (aware local datetime), topic, duration_min}"""
    now = now or datetime.now().astimezone()
    low = text.lower()
    m = re.search(r"(?:setup|set up|schedule|arrange|book)(?: a)? meeting"
                  r"(?: with (.+?))?(?: (tomorrow|today|tonight|next \w+|\w+day))?"
                  r"(?: at (\d{1,2})(?::(\d{2}))?\s*(am|pm)?)?"
                  r"(?: about (.+))?$", low.strip(" .!?"))
    if not m:
        return None
    who = (m.group(1) or "").strip()
    # who may have swallowed day/time words; trim them off the end
    who = re.sub(r"\s+(tomorrow|today|tonight|at|on)$", "", who).strip()
    day_word, hour, minute, ampm, topic = m.group(2), m.group(3), m.group(4), m.group(5), m.group(6)
    # Also catch "tomorrow at 5pm" anywhere if regex split differently
    if not day_word:
        dm = re.search(r"\b(tomorrow|today|tonight)\b", low)
        day_word = dm.group(1) if dm else None
    if not hour:
        tm = re.search(r"\bat (\d{1,2})(?::(\d{2}))?\s*(am|pm)\b", low)
        if tm:
            hour, minute, ampm = tm.group(1), tm.group(2), tm.group(3)
    if topic:
        topic = topic.strip(" .")
    else:
        tm2 = re.search(r"\babout (.+)$", low)
        topic = tm2.group(1).strip(" .") if tm2 else ""
    hour_i = int(hour) if hour else 10
    minute_i = int(minute or 0)
    if ampm:
        if ampm == "pm" and hour_i < 12:
            hour_i += 12
        if ampm == "am" and hour_i == 12:
            hour_i = 0
    elif hour_i < 8:
        hour_i += 12  # "at 5" for a meeting usually means 5 PM
    target = now.replace(hour=hour_i % 24, minute=minute_i, second=0, microsecond=0)
    if day_word == "tomorrow":
        target += timedelta(days=1)
    elif day_word and day_word.replace("next ", "") in WEEKDAYS:
        want = WEEKDAYS[day_word.replace("next ", "")]
        delta = (want - now.weekday()) % 7 or 7
        target += timedelta(days=delta)
    elif target <= now:
        target += timedelta(days=1)
    return {"who": who, "when": target, "topic": topic or "Meeting",
            "duration_min": 60}


def make_ics(title: str, start: datetime, duration_min: int = 60,
             description: str = "", attendee_email: str = "") -> str:
    fmt = "%Y%m%dT%H%M%S"
    end = start + timedelta(minutes=duration_min)
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//JARVIS//ClickLytics//EN",
             "BEGIN:VEVENT", f"UID:jarvis-{int(start.timestamp())}@clicklytics",
             f"DTSTAMP:{datetime.now().strftime(fmt)}",
             f"DTSTART:{start.strftime(fmt)}", f"DTEND:{end.strftime(fmt)}",
             f"SUMMARY:{title}", f"DESCRIPTION:{description}"]
    if attendee_email:
        lines.append(f"ATTENDEE;RSVP=TRUE:mailto:{attendee_email}")
    lines += ["BEGIN:VALARM", "TRIGGER:-PT15M", "ACTION:DISPLAY",
              "DESCRIPTION:Meeting reminder", "END:VALARM",
              "END:VEVENT", "END:VCALENDAR"]
    return "\r\n".join(lines) + "\r\n"


def calendar_template_url(title: str, start: datetime, duration_min: int = 60,
                          details: str = "", guest: str = "") -> str:
    fmt = "%Y%m%dT%H%M%S"
    end = start + timedelta(minutes=duration_min)
    url = ("https://calendar.google.com/calendar/render?action=TEMPLATE"
           f"&text={quote(title)}&dates={start.strftime(fmt)}/{end.strftime(fmt)}"
           f"&details={quote(details)}")
    if guest:
        url += f"&add={quote(guest)}"
    return url


def placement_to_board(pieces: list[dict]) -> chess.Board | None:
    board = chess.Board(fen=None)
    board.clear()
    types = {"king": chess.KING, "queen": chess.QUEEN, "rook": chess.ROOK,
             "bishop": chess.BISHOP, "knight": chess.KNIGHT, "pawn": chess.PAWN}
    for p in pieces:
        try:
            board.set_piece_at(chess.parse_square(p["square"]),
                               chess.Piece(types[p["type"]],
                                           chess.WHITE if p["color"] == "white" else chess.BLACK))
        except Exception:
            return None
    return board


def infer_opponent_move(before: chess.Board, pieces: list[dict]) -> chess.Move | None:
    """Find the legal move from `before` whose resulting placement matches
    the observed pieces (castling/en-passant/promotion included)."""
    observed = placement_to_board(pieces)
    if observed is None:
        return None
    want = observed.board_fen()
    for move in before.legal_moves:
        trial = before.copy()
        trial.push(move)
        if trial.board_fen() == want:
            return move
    return None


class TaskAgent:
    def __init__(self, db, config_store, hub, ollama, logger):
        self.db, self.config_store, self.hub = db, config_store, hub
        self.ollama, self.logger = ollama, logger
        self.browser = BrowserAgent(logger, hub)
        self._thread: threading.Thread | None = None
        self._cancel = threading.Event()
        self.running_task: str | None = None

    # -- progress reporting -------------------------------------------------
    def progress(self, message: str, speak: bool = False):
        self.hub.publish("log", {"level": "info", "message": f"🤖 {message}"})
        self.hub.publish("agent_progress", {"message": message, "speak": speak,
                                            "task": self.running_task})

    def cancel(self) -> bool:
        if self.running_task:
            self._cancel.set()
            self.progress("Stopping current task, Sir.", speak=True)
            return True
        return False

    def _run_background(self, name: str, fn) -> dict:
        if self.running_task:
            return {"reply": f"I'm already working on {self.running_task}, Sir. "
                             "Say 'stop task' to cancel it.", "success": False,
                    "action": "agent_busy"}
        self._cancel.clear()
        self.running_task = name

        def runner():
            try:
                fn()
            except Exception as exc:  # noqa: BLE001
                self.logger.exception("agent task failed")
                self.progress(f"Task hit a problem: {exc}", speak=True)
            finally:
                self.running_task = None
        self._thread = threading.Thread(target=runner, name="jarvis-agent", daemon=True)
        self._thread.start()
        return {"reply": f"On it, Sir — {name}. I'll keep you posted.",
                "success": True, "action": "agent_task", "data": {"task": name}}

    # -- meeting ------------------------------------------------------------
    def setup_meeting(self, text: str, sir: str = "Sir") -> dict:
        parsed = parse_meeting(text)
        if not parsed:
            return {"reply": f"I couldn't parse that meeting, {sir}. Try: "
                             "'setup meeting with Ahmed tomorrow at 5pm about admissions'.",
                    "success": False, "action": "meeting"}
        cfg = self.config_store.get()
        who, when, topic = parsed["who"], parsed["when"], parsed["topic"]
        contact = resolve_contact(cfg, who) if who else None
        guest = (contact or {}).get("email", "")
        title = f"Meeting with {who.title()}" if who else "Meeting"
        if topic and topic.lower() != "meeting":
            title += f" — {topic}"
        details = f"Set up by J.A.R.V.I.S. Topic: {topic}."
        # 1) .ics in Downloads
        ics_path = Path.home() / "Downloads" / f"JARVIS-Meeting-{when.strftime('%Y%m%d-%H%M')}.ics"
        try:
            ics_path.parent.mkdir(parents=True, exist_ok=True)
            ics_path.write_text(make_ics(title, when, parsed["duration_min"], details, guest),
                                encoding="utf-8")
        except Exception:
            ics_path = None
        # 2) local reminder 15 min before
        reminder_at = when - timedelta(minutes=15)
        from datetime import timezone
        self.db.create("reminders", {"text": f"Meeting with {who or 'your guest'} about {topic} "
                                             f"at {when.strftime('%I:%M %p')}",
                                     "due_at": reminder_at.astimezone(timezone.utc).isoformat(),
                                     "done": 0})
        # 3) Google Calendar template (one-click save; no OAuth needed)
        url = calendar_template_url(title, when, parsed["duration_min"], details, guest)
        res = platform_auto.open_external(url, cfg)
        when_str = when.strftime("%A %d %B at %I:%M %p").replace(" 0", " ")
        reply = (f"Meeting set up, {sir}: {title}, {when_str}. "
                 f"I've opened Google Calendar with everything filled in — press Save to confirm"
                 + (f" and invite {guest}" if guest else
                    " (no email saved for the guest, so no invite attached)")
                 + f". A calendar file is in Downloads and I'll remind you 15 minutes before.")
        if not res["success"]:
            reply += f" (Browser didn't open: {res.get('reason')})"
        self.progress(f"Meeting ready: {title} · {when_str}")
        return {"reply": reply, "success": True, "action": "meeting",
                "data": {"when": when.isoformat(), "ics": str(ics_path) if ics_path else None,
                         "calendar_url": url, "guest": guest}}

    # -- research to note -----------------------------------------------------
    async def research_to_note(self, topic: str, sir: str = "Sir") -> dict:
        self.progress(f"Researching: {topic}")
        snippets = []
        try:
            import httpx
            async with httpx.AsyncClient(timeout=15.0, trust_env=False, follow_redirects=True,
                                         headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}) as client:
                resp = await client.get(
                    f"https://html.duckduckgo.com/html/?q={quote_plus(topic)}")
                html = resp.text
            for m in re.finditer(r'class="result__a"[^>]*>(.*?)</a>.*?class="result__snippet"[^>]*>(.*?)</a>',
                                 html, re.S):
                clean = lambda s: re.sub(r"<[^>]+>", "", s).strip()  # noqa: E731
                snippets.append(f"- {clean(m.group(1))}: {clean(m.group(2))}")
                if len(snippets) >= 8:
                    break
        except Exception as exc:  # noqa: BLE001
            self.logger.warning("research fetch failed: %s", exc)
        if not snippets:
            return {"reply": f"I couldn't fetch web results for '{topic}', {sir} — "
                             "check the internet connection and try again.",
                    "success": False, "action": "research"}
        body = "\n".join(snippets)
        summary = ""
        status = await self.ollama.status()
        if status["available"] and status.get("model_present"):
            ai = await self.ollama.chat([
                {"role": "system", "content":
                 "Summarise these search results into a clear, useful note with "
                 "headings and bullet points. Only use the given information."},
                {"role": "user", "content": f"Topic: {topic}\n\n{body}"}])
            if ai["success"]:
                summary = ai["reply"]
        note_text = f"Research: {topic}\n\n{summary or body}\n\nSources:\n{body}"
        item = self.db.create("notes", {"title": f"Research: {topic}", "content": note_text})
        self.progress(f"Research note saved: {topic}")
        spoken = (summary.split(".")[0] + ".") if summary else snippets[0][:160]
        return {"reply": f"Research done, {sir}. {spoken} Full note saved in your notes.",
                "success": True, "action": "research", "data": {"note": item}}

    # -- chess ----------------------------------------------------------------
    def start_chess(self, level: int = 3, sir: str = "Sir") -> dict:
        if not self.browser.available():
            return {"reply": f"Browser automation isn't available in this build, {sir}.",
                    "success": False, "action": "chess"}
        return self._run_background(f"chess game vs bot (level {level})",
                                    lambda: self._chess_loop(level, sir))

    def _chess_loop(self, level: int, sir: str):
        browser = self.browser
        site = None
        for name, url in (("chess.com", "https://www.chess.com/play/computer"),
                          ("lichess", "https://lichess.org/play/computer")):
            try:
                browser.goto(url)
                browser.ensure_page().wait_for_timeout(2500)
                text = browser.page_text(2000).lower()
                if "log in" in text and "play" not in text:
                    self.progress(f"{name} wants a login — trying the next site.")
                    continue
                site = name
                break
            except Exception as exc:  # noqa: BLE001
                self.progress(f"Couldn't open {name}: {exc}")
        if not site:
            self.progress("Couldn't open a chess site, Sir. Check the connection "
                          "and say 'play chess' again.", speak=True)
            return
        self.progress(f"Playing on {site} against the bot, level {level}.", speak=True)
        # Start the game: click through common start buttons / level picker.
        for _ in range(3):
            if browser.click_text("Play", "New Game", "Start Game", "Play vs Computer",
                                  "Play Computer", timeout_ms=2500):
                browser.ensure_page().wait_for_timeout(1500)
            pieces = browser.read_board_pieces()
            if len(pieces) >= 30:
                break
        # Level selection (lichess shows levels 1-8; chess.com bots vary)
        browser.click_text(f"Level {level}", str(level), timeout_ms=1500)
        browser.click_text("Play", "Start", timeout_ms=2000)
        browser.ensure_page().wait_for_timeout(2000)

        board = chess.Board()
        depth = 2 if level <= 2 else 3
        move_no = 0
        while not self._cancel.is_set() and not board.is_game_over():
            pieces = browser.read_board_pieces()
            if len(pieces) < 2:
                self.progress("I can't see the board — if a login or popup is "
                              "showing, please clear it; I'll keep watching.", speak=True)
                for _ in range(15):
                    if self._cancel.is_set():
                        return
                    time.sleep(2)
                    pieces = browser.read_board_pieces()
                    if len(pieces) >= 2:
                        break
                if len(pieces) < 2:
                    self.progress("Still no board visible, Sir — stopping the chess task.",
                                  speak=True)
                    return
            observed = placement_to_board(pieces)
            if observed is not None and observed.board_fen() != board.board_fen():
                # Opponent (or the site) moved: infer it.
                move = infer_opponent_move(board, pieces)
                if move is None:
                    # Maybe it's our move already reflected, or a fresh game.
                    if observed.board_fen() == chess.Board().board_fen():
                        board = chess.Board()
                    else:
                        time.sleep(1.5)
                        continue
                else:
                    san = describe_move(board, move)
                    board.push(move)
                    self.progress(f"Bot played {san}.")
                    if board.is_game_over():
                        break
            if board.turn != chess.WHITE:
                time.sleep(1.0)
                continue
            move = choose_move(board, Path(self.config_store.data_dir), depth=depth)
            if move is None:
                break
            san = describe_move(board, move)
            if not browser.play_move(move.uci()):
                self.progress("I couldn't click that move on the board, Sir.", speak=True)
                return
            board.push(move)
            move_no += 1
            self.progress(f"I played {san}.", speak=(move_no % 4 == 1))
            time.sleep(1.2)
        result = board.result() if board.is_game_over() else "stopped"
        self.progress(f"Chess game {result}, Sir. Board stays open for you.", speak=True)
