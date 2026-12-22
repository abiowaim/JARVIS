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


WORD_HOURS = {"one":1,"two":2,"three":3,"four":4,"five":5,"six":6,"seven":7,
              "eight":8,"nine":9,"ten":10,"eleven":11,"twelve":12}


def _extract_time(low: str):
    """(hour, minute, ampm) from '5pm', '5:30 pm', '17:00', 'five pm', '5 o'clock'."""
    m = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b", low)
    if m:
        return int(m.group(1)), int(m.group(2) or 0), m.group(3)
    m = re.search(r"\b(1[3-9]|2[0-3]):([0-5]\d)\b", low)
    if m:
        return int(m.group(1)), int(m.group(2)), None
    m = re.search(r"\b(" + "|".join(WORD_HOURS) + r")\s*(am|pm|o'clock)?\b", low)
    if m and (m.group(2) or "at " in low):
        return WORD_HOURS[m.group(1)], 0, m.group(2) if m.group(2) in ("am","pm") else None
    m = re.search(r"\bat (\d{1,2})(?::(\d{2}))?\b", low)
    if m:
        return int(m.group(1)), int(m.group(2) or 0), None
    return None


def _resolve_when(low: str, now: datetime, default_hour: int = 10,
                  evening_default: bool = True) -> datetime:
    """Resolve day+time words in text to an aware local datetime."""
    rel = re.search(r"\bin (\d+(?:\.\d+)?)\s*(minute|hour|day)s?\b", low)
    if rel:
        amount = float(rel.group(1))
        delta = {"minute": timedelta(minutes=amount),
                 "hour": timedelta(hours=amount),
                 "day": timedelta(days=amount)}[rel.group(2)]
        return now + delta
    t = _extract_time(low)
    hour, minute, ampm = t if t else (default_hour, 0, None)
    if ampm == "pm" and hour < 12:
        hour += 12
    elif ampm == "am" and hour == 12:
        hour = 0
    elif not ampm and evening_default and hour < 8:
        hour += 12  # "at 5" for meetings/alarms usually means 5 PM
    target = now.replace(hour=hour % 24, minute=minute, second=0, microsecond=0)
    if "tomorrow" in low or "tomorow" in low or "tommorow" in low:
        target += timedelta(days=1)
    elif "tonight" in low:
        if target <= now:
            target += timedelta(days=1)
    else:
        wm = re.search(r"\b(next )?(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", low)
        if wm:
            want = WEEKDAYS[wm.group(2)]
            delta = (want - now.weekday()) % 7
            if delta == 0 and (wm.group(1) or target <= now):
                delta = 7
            target += timedelta(days=delta)
        elif target <= now:
            target += timedelta(days=1)
    return target


def parse_meeting(text: str, now: datetime | None = None) -> dict | None:
    """Many phrasings: 'setup meeting with Ahmed tomorrow at 5pm about
    admissions', 'schedule a meeting tomorrow 5 pm with Ahmed', 'meeting
    with Ahmed next Monday at 17:00', 'book meeting about fees friday 11am'."""
    now = now or datetime.now().astimezone()
    low = " " + text.lower().strip(" .!?") + " "
    if "meeting" not in low:
        return None
    if not re.search(r"\b(setup|set up|schedule|arrange|book|create|fix|plan|organize|organise)\b", low) \
            and not re.match(r"\s*meeting\b", low):
        return None
    # topic: about/regarding/for <topic> at end
    topic = ""
    tm = re.search(r"\b(?:about|regarding|on the topic of)\s+(.+)$", low.strip())
    if tm:
        topic = tm.group(1).strip(" .")
        # topic may swallow trailing day/time: "about fees friday 11am"
        topic = re.sub(r"\s+(tomorrow|today|tonight|next\s+\w+|monday|tuesday|wednesday|thursday|friday|saturday|sunday)?\s*(at\s+)?\d{1,2}(:\d{2})?\s*(am|pm)?$", "", topic).strip()
        topic = re.sub(r"\s+(tomorrow|today|tonight)$", "", topic).strip()
    # who: with <name> until day/time/about/end
    who = ""
    wm = re.search(r"\bwith\s+([a-z][a-z .'-]*?)(?=\s+(?:tomorrow|today|tonight|next|at|on|about|regarding)\b|\s+\d|\s*$)", low)
    if wm:
        who = re.sub(r"\s+(tomorrow|today|tonight|at|on)$", "", wm.group(1)).strip()
    when = _resolve_when(low, now, default_hour=10)
    dur = re.search(r"\bfor (\d+)\s*(minute|hour)s?\b", low)
    duration = 60
    if dur:
        duration = int(dur.group(1)) * (60 if dur.group(2) == "hour" else 1)
    return {"who": who, "when": when, "topic": topic or "Meeting",
            "duration_min": duration}


def parse_alarm(text: str, now: datetime | None = None) -> dict | None:
    """'set alarm for 7am', 'set an alarm tomorrow 5 pm', 'wake me at 6',
    'alarm in 10 minutes', 'set alarm for 17:00 called class'."""
    now = now or datetime.now().astimezone()
    low = text.lower().strip(" .!?")
    if not re.search(r"\b(alarm|wake me)\b", low):
        return None
    if re.search(r"\b(cancel|delete|remove|turn off|stop)\b", low):
        return {"cancel": True}
    label = ""
    lm = re.search(r"\b(?:called|named|for)\s+(.+)$", low)
    when = _resolve_when(low, now, default_hour=7, evening_default=False)
    if lm and not re.search(r"\d|am|pm|tomorrow|today|minute|hour", lm.group(1)):
        label = lm.group(1).strip(" .")
    return {"when": when, "label": label or "Alarm"}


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
    # Lichess first: full guest play vs computer, no login wall. chess.com
    # is secondary (it frequently pushes sign-up). Every step is logged
    # and spoken; failures name the exact step + next action and save a
    # screenshot under <data_dir>/logs/.
    def start_chess(self, level: int = 3, sir: str = "Sir") -> dict:
        if not self.browser.available():
            return {"reply": f"Browser automation isn't available in this build, {sir}. "
                             "Next: update JARVIS to the latest build, then try again.",
                    "success": False, "action": "chess"}
        return self._run_background(f"chess game vs bot (level {level})",
                                    lambda: self._chess_loop(level, sir))

    def _chess_screenshot(self) -> str | None:
        ts = datetime.now().strftime("%Y%m%d-%H%M%S")
        path = Path(self.config_store.data_dir) / "logs" / f"chess-failure-{ts}.png"
        if self.browser.screenshot(str(path)):
            self.progress(f"Failure screenshot saved: {path}")
            return str(path)
        self.progress("Could not save a failure screenshot.")
        return None

    def _chess_fail(self, step: str, site: str, reason: str, sir: str,
                    next_hint: str):
        """Screenshot + spoken exact-step failure. Always returns None."""
        self._chess_screenshot()
        self.progress(f"I failed at {step} on {site} because {reason}, {sir}. "
                      f"Next: {next_hint}", speak=True)
        return None

    def _wait_for_pieces(self, min_pieces: int = 2, timeout_s: float = 20.0):
        deadline = time.time() + timeout_s
        pieces: list[dict] = []
        while time.time() < deadline and not self._cancel.is_set():
            try:
                pieces = self.browser.read_board_pieces()
            except Exception as exc:  # noqa: BLE001
                self.progress(f"Reading the board failed: {exc}")
                return []
            if len(pieces) >= min_pieces:
                return pieces
            time.sleep(1.0)
        return pieces

    def _game_started(self) -> bool:
        """A setup page also shows 32 preview pieces, so 'board visible'
        is not 'game started'. Look for in-game markers instead."""
        url = self.browser.page_url()
        # lichess game URL: lichess.org/<8-char id>[/white|black]
        if re.search(r"lichess\.org/[A-Za-z0-9]{8}(/|$)", url):
            return True
        text = self.browser.page_text(3000).lower()
        return any(marker in text for marker in (
            "resign", "abort game", "offer draw", "your turn",
            "white to move", "black to move", "game over"))

    def _start_game_on_site(self, name: str, urls: tuple[str, ...],
                            level: int, sir: str) -> list[dict] | None:
        """Open site, click through setup. Returns starting pieces, or
        None after logging why (caller falls through to the next site)."""
        browser = self.browser
        opened = False
        last_err = ""
        for url in urls:
            self.progress(f"Opening {name} ({url})…", speak=True)
            try:
                browser.goto(url)
                browser.ensure_page().wait_for_timeout(2500)
                opened = True
                break
            except Exception as exc:  # noqa: BLE001
                last_err = str(exc)
                self.progress(f"Couldn't open {url}: {exc}")
        if not opened:
            self.progress(f"Couldn't open {name}: {last_err}")
            return None
        # Cookie/consent banners first, they swallow clicks.
        browser.click_text("Accept all", "Accept", "Allow all", "I agree",
                           timeout_ms=1200)
        text = browser.page_text(2000).lower()
        if name == "chess.com" and ("sign up" in text or "log in" in text) \
                and "play vs computer" not in text and "new game" not in text:
            self.progress("chess.com is showing a login/sign-up wall.")
            return None

        self.progress(f"Choosing level {level} and starting the game on {name}…",
                      speak=True)
        # One click per round, re-checking state: setup pages show level,
        # colour and Play in varying order; clicking everything blindly
        # can start the wrong game or navigate away.
        click_plan = [
            (f"Level {level}",),
            ("White", "Play as White"),
            ("Play vs Computer", "Play Computer", "New game", "New Game"),
            ("Play", "Start Game", "Start"),
            (f"Level {level}", str(level)),
            ("Play", "Start", "New game", "New Game"),
        ]
        for step_no, texts in enumerate(click_plan, 1):
            if self._cancel.is_set():
                return None
            if self._game_started():
                break
            clicked = browser.click_text(*texts, timeout_ms=2000)
            self.progress(f"Start step {step_no} on {name}: "
                          f"{'clicked ' + '/'.join(texts) if clicked else 'no ' + '/'.join(texts) + ' button found'}")
            browser.ensure_page().wait_for_timeout(1500)
        pieces = self._wait_for_pieces(min_pieces=30, timeout_s=15)
        if len(pieces) >= 30 and self._game_started():
            self.progress(f"Board found on {name} — game is live "
                          f"({len(pieces)} pieces).", speak=True)
            return pieces
        if len(pieces) >= 30:
            # Board full but no in-game markers: could be a started game
            # whose markers we don't know, or a stuck setup preview.
            # Give it one last Play click, then trust the board.
            browser.click_text("Play", "Start", timeout_ms=1500)
            browser.ensure_page().wait_for_timeout(1500)
            pieces = self._wait_for_pieces(min_pieces=30, timeout_s=8)
            if len(pieces) >= 30:
                self.progress(f"Board found on {name} ({len(pieces)} pieces); "
                              "no in-game markers seen, proceeding anyway.",
                              speak=True)
                return pieces
        self.progress(f"No started game on {name} "
                      f"(pieces visible: {len(pieces)}).")
        return None

    def _move_reflected(self, expected: chess.Board, pieces: list[dict]) -> bool:
        """True if the site board matches `expected` (our move landed),
        or matches expected + a legal bot reply (bot already moved)."""
        observed = placement_to_board(pieces)
        if observed is None:
            return False
        if observed.board_fen() == expected.board_fen():
            return True
        return infer_opponent_move(expected, pieces) is not None

    def _chess_loop(self, level: int, sir: str):
        browser = self.browser
        sites = (("lichess", ("https://lichess.org/play/computer",
                               "https://lichess.org/setup/ai")),
                 ("chess.com", ("https://www.chess.com/play/computer",)))
        site, pieces, failures = None, None, []
        for name, urls in sites:
            if self._cancel.is_set():
                return
            try:
                pieces = self._start_game_on_site(name, urls, level, sir)
            except Exception as exc:  # noqa: BLE001
                self.logger.exception("chess start failed on %s", name)
                pieces = None
                failures.append(f"{name}: {exc}")
                self.progress(f"Starting on {name} hit a problem: {exc}")
            if pieces:
                site = name
                break
            failures.append(f"{name}: game did not start")
            if name == "lichess":
                self.progress("Lichess didn't start — trying chess.com instead, "
                              f"{sir}.", speak=True)
        if not site:
            self._chess_fail(
                "starting the game", "lichess and chess.com",
                "; ".join(failures) or "no board appeared",
                sir, "check the browser window I opened — clear any popup "
                     "or login prompt — then say 'play chess' again. "
                     "The screenshot in the logs folder shows what I saw.")
            return

        box = None
        try:
            box = browser.board_box()
        except Exception:  # noqa: BLE001
            pass
        our_color = chess.BLACK if (box and box.get("flipped")) else chess.WHITE
        self.progress(f"Playing on {site} as "
                      f"{'Black' if our_color == chess.BLACK else 'White'} "
                      f"against the bot, level {level}.", speak=True)
        board = chess.Board()
        depth = 2 if level <= 2 else 3
        move_no = 0
        while not self._cancel.is_set() and not board.is_game_over():
            pieces = self._wait_for_pieces(min_pieces=2, timeout_s=30)
            if len(pieces) < 2:
                self._chess_fail(
                    "reading the board", site,
                    "no pieces are visible (a login or popup may be covering it)",
                    sir, "clear whatever is covering the board in the browser "
                         "window, then say 'play chess' again.")
                return
            observed = placement_to_board(pieces)
            if observed is not None and observed.board_fen() != board.board_fen():
                move = infer_opponent_move(board, pieces)
                if move is None:
                    if observed.board_fen() == chess.Board().board_fen():
                        board = chess.Board()
                        self.progress("Fresh board detected — new game.")
                    else:
                        time.sleep(1.5)  # mid-animation / partial read
                        continue
                else:
                    san = describe_move(board, move)
                    board.push(move)
                    self.progress(f"Bot played {san}.")
                    if board.is_game_over():
                        break
            if board.turn != our_color:
                time.sleep(1.0)
                continue
            move = choose_move(board, Path(self.config_store.data_dir), depth=depth)
            if move is None:
                break
            san = describe_move(board, move)
            expected = board.copy()
            expected.push(move)
            self.progress(f"Playing {san}…")
            landed = False
            for attempt, how in ((1, "click"), (2, "drag")):
                try:
                    ok = (browser.play_move(move.uci()) if how == "click"
                          else browser.drag_move(move.uci()))
                except Exception as exc:  # noqa: BLE001
                    self.progress(f"Move attempt {attempt} ({how}) errored: {exc}")
                    ok = False
                if not ok:
                    continue
                for _ in range(6):  # bot may reply within this window too
                    time.sleep(0.6)
                    if self._move_reflected(expected,
                                            browser.read_board_pieces()):
                        landed = True
                        break
                if landed:
                    break
                self.progress(f"{san} didn't register via {how}"
                              + (" — retrying with a drag." if how == "click"
                                 else "."))
            if not landed:
                self._chess_fail(
                    f"playing my move {san}", site,
                    "the board did not change after both click-click and drag",
                    sir, "click the move yourself in the browser window, or "
                         "say 'play chess' to restart. The screenshot in the "
                         "logs folder shows the board I saw.")
                return
            board = expected
            move_no += 1
            self.progress(f"I played {san}.", speak=True)
            time.sleep(1.2)
        result = board.result() if board.is_game_over() else "stopped"
        self.progress(f"Chess game {result}, {sir}. Board stays open for you.",
                      speak=True)
