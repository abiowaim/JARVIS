"""Headed browser automation via Playwright using the user's installed
Chrome/Edge (channel), falling back to installed executable paths, then
bundled Chromium (auto-installing it once if missing). Every launch
attempt/failure is logged to the hub so the user can see what happened.
Runs in a worker thread; user watches and can take over.
Never enters passwords/payment."""
from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
from pathlib import Path

CHROME_INSTALL_URL = "https://www.google.com/chrome/"

_PIECE_TYPES = {"k": "king", "q": "queen", "r": "rook",
                "b": "bishop", "n": "knight", "p": "pawn"}
_LICHESS_PIECE_RE = re.compile(
    r"\b(white|black)\b.*?\b(king|queen|rook|bishop|knight|pawn)\b|"
    r"\b(king|queen|rook|bishop|knight|pawn)\b.*?\b(white|black)\b")
_TRANSLATE_RE = re.compile(
    r"translate\(\s*(-?[\d.]+)(?:px)?\s*,\s*(-?[\d.]+)(?:px)?\s*\)")


# -- pure helpers (unit-tested, no browser) --------------------------------

def parse_chesscom_classes(class_strings) -> list[dict]:
    """chess.com piece element classes -> pieces.

    e.g. ["piece wp square-52", "piece bk square-85", "highlight square-11"]
    -> white pawn e2, black king h5. square-<file 1-8><rank 1-8>.
    Junk / out-of-range entries are skipped, never raise."""
    out = []
    for cls in class_strings or []:
        if not isinstance(cls, str):
            continue
        pm = re.search(r"\b([wb])([kqrbnp])\b", cls)
        sm = re.search(r"\bsquare-([1-8])([1-8])\b", cls)
        if not pm or not sm:
            continue
        out.append({"color": "white" if pm.group(1) == "w" else "black",
                    "type": _PIECE_TYPES[pm.group(2)],
                    "square": "abcdefgh"[int(sm.group(1)) - 1] + sm.group(2)})
    return out


def parse_lichess_pieces(raw) -> list[dict]:
    """Raw lichess cg-board data -> pieces.

    Accepts either the dict our JS returns
    {flipped, board:{x,y,w,h}, pieces:[{cls, transform, left, top}]}
    (left/top relative to the board's top-left) or a bare list of such
    piece dicts (then each needs board_width/sq or col/row). Piece dicts
    may also carry explicit color/type/square. Junk is skipped."""
    flipped = False
    board_w = None
    entries = raw
    if isinstance(raw, dict):
        flipped = bool(raw.get("flipped"))
        board = raw.get("board") or {}
        board_w = board.get("w") or board.get("width")
        entries = raw.get("pieces") or []
    out = []
    for entry in entries or []:
        if not isinstance(entry, dict):
            continue
        color, ptype = entry.get("color"), entry.get("type")
        if color not in ("white", "black") or ptype not in _PIECE_TYPES.values():
            cls = entry.get("cls") or entry.get("class") or entry.get("className") or ""
            m = _LICHESS_PIECE_RE.search(cls)
            if not m:
                continue
            color = m.group(1) or m.group(4)
            ptype = m.group(2) or m.group(3)
        square = entry.get("square")
        if not (isinstance(square, str) and re.fullmatch(r"[a-h][1-8]", square)):
            col = entry.get("col", entry.get("file_index"))
            row = entry.get("row", entry.get("rank_index"))
            if col is None or row is None:
                sq = entry.get("sq") or ((board_w or entry.get("board_width") or 0) / 8)
                if not sq:
                    continue
                tm = _TRANSLATE_RE.search(entry.get("transform") or "")
                if tm:
                    px, py = float(tm.group(1)), float(tm.group(2))
                elif entry.get("left") is not None and entry.get("top") is not None:
                    px, py = float(entry["left"]), float(entry["top"])
                else:
                    continue
                col, row = round(px / sq), round(py / sq)
            col, row = int(col), int(row)
            if flipped:
                col, row = 7 - col, 7 - row
            if not (0 <= col <= 7 and 0 <= row <= 7):
                continue
            square = "abcdefgh"[col] + str(8 - row)
        out.append({"color": color, "type": ptype, "square": square})
    return out


def square_to_xy(square: str, box: dict, flipped: bool | None = None) -> tuple[float, float]:
    """Centre pixel of `square` ('e2') inside board box {x,y,w,h}
    (width/height/left/top aliases accepted). flipped=None uses
    box['flipped']."""
    if flipped is None:
        flipped = bool((box or {}).get("flipped"))
    x0 = float(box.get("x", box.get("left", 0)))
    y0 = float(box.get("y", box.get("top", 0)))
    w = float(box.get("w", box.get("width", 0)))
    h = float(box.get("h", box.get("height", w)))
    file = ord(square[0].lower()) - ord("a")
    rank = int(square[1])
    col = 7 - file if flipped else file
    row = rank - 1 if flipped else 8 - rank
    return (x0 + w * (col + 0.5) / 8, y0 + h * (row + 0.5) / 8)


def windows_browser_candidates(env: dict | None = None) -> list[tuple[str, str]]:
    """(label, path) for Chrome/Edge install locations on Windows,
    in preference order. Pure: caller checks existence."""
    env = os.environ if env is None else env
    roots = [env.get("ProgramFiles"), env.get("ProgramFiles(x86)"),
             env.get("LOCALAPPDATA"), env.get("LocalAppData")]
    rel = [("Chrome", r"Google\Chrome\Application\chrome.exe"),
           ("Edge", r"Microsoft\Edge\Application\msedge.exe")]
    out, seen = [], set()
    for label, suffix in rel:
        for root in roots:
            if not root:
                continue
            path = str(Path(root) / suffix.replace("\\", "/"))
            # Keep Windows separators in the reported path on any OS.
            path = root.rstrip("\\/") + "\\" + suffix
            if path.lower() not in seen:
                seen.add(path.lower())
                out.append((label, path))
    return out


def find_installed_browsers(env: dict | None = None, exists=None) -> list[tuple[str, str]]:
    exists = exists or (lambda p: Path(p).exists())
    return [(label, path) for label, path in windows_browser_candidates(env)
            if exists(path)]


def _short_err(exc: Exception, limit: int = 300) -> str:
    text = " ".join(str(exc).split())
    return text[:limit] + ("…" if len(text) > limit else "")


class BrowserAgent:
    def __init__(self, logger, hub=None):
        self.logger = logger
        self.hub = hub
        self._lock = threading.Lock()
        self._pw = None
        self._browser = None
        self._page = None
        self.cancelled = False
        self._install_attempted = False

    def _log(self, message: str):
        self.logger.info("[browser] %s", message)
        if self.hub:
            self.hub.publish("log", {"level": "info", "message": f"🌐 {message}"})

    def available(self) -> bool:
        try:
            import playwright  # noqa: F401
            return True
        except Exception:
            return False

    # -- launch --------------------------------------------------------------
    def _try_launch(self, label: str, **kwargs):
        self._log(f"Trying to launch browser via {label}…")
        try:
            browser = self._pw.chromium.launch(
                headless=False, args=["--start-maximized"], **kwargs)
        except Exception as exc:  # noqa: BLE001
            self._log(f"Launch via {label} failed: {_short_err(exc)}")
            return None, exc
        self._log(f"Browser launched via {label}.")
        return browser, None

    def _playwright_install_cmd(self) -> list[str] | None:
        """Command to `playwright install chromium`. In a frozen
        (PyInstaller) build sys.executable is JARVIS.exe, so drive the
        bundled Playwright driver directly instead of `-m playwright`."""
        if not getattr(sys, "frozen", False):
            return [sys.executable, "-m", "playwright", "install", "chromium"]
        try:
            import playwright
            driver = Path(playwright.__file__).resolve().parent / "driver"
            node = driver / ("node.exe" if os.name == "nt" else "node")
            cli = driver / "package" / "cli.js"
            if node.exists() and cli.exists():
                return [str(node), str(cli), "install", "chromium"]
            self._log(f"Bundled Playwright driver incomplete "
                      f"(node={node.exists()}, cli={cli.exists()} at {driver}).")
        except Exception as exc:  # noqa: BLE001
            self._log(f"Could not locate Playwright driver: {_short_err(exc)}")
        return None

    def _install_bundled_chromium(self, timeout_s: int = 300) -> bool:
        if self._install_attempted:
            self._log("Chromium install already attempted this session; not retrying.")
            return False
        self._install_attempted = True
        cmd = self._playwright_install_cmd()
        if not cmd:
            return False
        self._log("Bundled Chromium is missing — downloading it now "
                  f"({' '.join(cmd)}). This can take a few minutes…")
        try:
            proc = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, errors="replace")
            try:
                for line in proc.stdout:  # progress, line by line
                    line = line.strip()
                    if line:
                        self._log(f"Chromium install: {line[:200]}")
                rc = proc.wait(timeout=timeout_s)
            except subprocess.TimeoutExpired:
                proc.kill()
                self._log(f"Chromium install timed out after {timeout_s}s.")
                return False
        except Exception as exc:  # noqa: BLE001
            self._log(f"Chromium install could not start: {_short_err(exc)}")
            return False
        self._log(f"Chromium install finished (exit code {rc}).")
        return rc == 0

    def ensure_page(self):
        """Launch (once) a headed browser. Returns page or raises with an
        actionable message naming the exact step that failed."""
        if self._page is not None:
            try:
                _ = self._page.url
                return self._page
            except Exception:
                self._page = self._browser = None
        try:
            from playwright.sync_api import sync_playwright
        except Exception as exc:  # noqa: BLE001
            self._log(f"Playwright is not importable in this build: {_short_err(exc)}")
            raise RuntimeError(
                "step 'load Playwright driver' failed — browser automation "
                f"is missing from this JARVIS build ({_short_err(exc)}). "
                "Next: update JARVIS to the latest build, then try again."
            ) from exc
        if self._pw is None:
            self._log("Starting Playwright driver…")
            try:
                self._pw = sync_playwright().start()
            except Exception as exc:  # noqa: BLE001
                self._log(f"Playwright driver failed to start: {_short_err(exc)}")
                raise RuntimeError(
                    "step 'start Playwright driver' failed — the bundled "
                    f"driver could not run ({_short_err(exc)}). Next: update "
                    "JARVIS to the latest build, then try again.") from exc

        attempts: list[tuple[str, dict]] = [
            ("installed Chrome (channel=chrome)", {"channel": "chrome"}),
            ("installed Edge (channel=msedge)", {"channel": "msedge"}),
        ]
        found = find_installed_browsers() if os.name == "nt" else []
        if os.name == "nt":
            self._log("Installed browsers found on disk: "
                      + (", ".join(p for _, p in found) or "none in the usual locations"))
        attempts += [(f"{label} at {path}", {"executable_path": path})
                     for label, path in found]
        attempts.append(("bundled Chromium", {}))

        failures = []
        for label, kwargs in attempts:
            self._browser, exc = self._try_launch(label, **kwargs)
            if self._browser is not None:
                break
            failures.append(f"{label}: {_short_err(exc, 160)}")
            # Bundled Chromium missing -> one guarded auto-install + retry.
            if label == "bundled Chromium" and self._install_bundled_chromium():
                self._browser, exc = self._try_launch(
                    "bundled Chromium (after install)")
                if self._browser is not None:
                    break
                failures.append(f"bundled Chromium after install: {_short_err(exc, 160)}")
        if self._browser is None:
            raise RuntimeError(
                "step 'launch browser' failed — tried "
                + "; ".join(failures)
                + f". Next: install Google Chrome from {CHROME_INSTALL_URL} "
                  "(free, no sign-in needed), then say 'play chess' again.")
        try:
            context = self._browser.new_context(viewport=None)
            self._page = context.new_page()
        except Exception as exc:  # noqa: BLE001
            self._log(f"Browser launched but opening a page failed: {_short_err(exc)}")
            raise RuntimeError(
                "step 'open browser page' failed after launch "
                f"({_short_err(exc)}). Next: close any stuck browser "
                "windows and try again.") from exc
        return self._page

    def goto(self, url: str, timeout_ms: int = 30000) -> str:
        page = self.ensure_page()
        self._log(f"Opening {url}")
        page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
        page.wait_for_timeout(1200)
        self._log(f"Opened {page.url}")
        return page.url

    def click_text(self, *texts: str, timeout_ms: int = 4000) -> bool:
        """Click the first matching button/link. Exact accessible-name /
        text matches are tried before substring matches so e.g. 'Play'
        doesn't hit a nav link before the real Play button."""
        page = self.ensure_page()
        for exact in (True, False):
            for text in texts:
                for locator in (
                    page.get_by_role("button", name=text, exact=exact),
                    page.get_by_role("link", name=text, exact=exact),
                    page.get_by_text(text, exact=exact),
                ):
                    try:
                        locator.first.click(timeout=timeout_ms)
                        self._log(f"Clicked '{text}'")
                        page.wait_for_timeout(1000)
                        return True
                    except Exception:
                        continue
        self._log(f"No clickable element found for: {', '.join(texts)}")
        return False

    def type_text(self, selector: str, text: str) -> bool:
        page = self.ensure_page()
        try:
            page.fill(selector, text, timeout=5000)
            return True
        except Exception:
            try:
                page.keyboard.type(text)
                return True
            except Exception:
                return False

    def page_text(self, limit: int = 4000) -> str:
        page = self.ensure_page()
        try:
            return (page.inner_text("body") or "")[:limit]
        except Exception:
            return ""

    def page_url(self) -> str:
        try:
            return self.ensure_page().url or ""
        except Exception:
            return ""

    def screenshot(self, path: str) -> bool:
        try:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            self.ensure_page().screenshot(path=path)
            self._log(f"Screenshot saved: {path}")
            return True
        except Exception as exc:  # noqa: BLE001
            self._log(f"Screenshot failed ({path}): {_short_err(exc)}")
            return False

    def close(self):
        try:
            if self._browser:
                self._browser.close()
        except Exception:
            pass
        try:
            if self._pw:
                self._pw.stop()
        except Exception:
            pass
        self._browser = self._page = self._pw = None

    # -- chess -------------------------------------------------------------
    def read_board_pieces(self) -> list[dict]:
        """Return [{color:'white'|'black', type:'pawn'|..., square:'e2'}]
        from lichess (cg-board) or chess.com (piece square-XX) DOM.
        JS only returns raw data; parsing happens in the pure helpers."""
        page = self.ensure_page()
        raw = page.evaluate("""() => {
          const board = document.querySelector('cg-board');
          if (board) {
            const rect = board.getBoundingClientRect();
            const flipped = !!document.querySelector(
              '.cg-wrap.orientation-black, cg-container.orientation-black');
            const pieces = [];
            board.querySelectorAll('piece').forEach(p => {
              const pr = p.getBoundingClientRect();
              pieces.push({cls: p.className || '',
                           transform: p.style.transform || '',
                           left: pr.left - rect.left,
                           top: pr.top - rect.top});
            });
            return {site: 'lichess', flipped,
                    board: {x: rect.x, y: rect.y, w: rect.width, h: rect.height},
                    pieces};
          }
          const classes = [];
          document.querySelectorAll('.piece').forEach(p => {
            if (typeof p.className === 'string') classes.push(p.className);
          });
          return {site: 'chesscom', classes};
        }""")
        if not isinstance(raw, dict):
            return []
        if raw.get("site") == "lichess":
            return parse_lichess_pieces(raw)
        return parse_chesscom_classes(raw.get("classes") or [])

    def board_box(self) -> dict | None:
        """{x,y,w,h,flipped} of the chess board element, or None."""
        page = self.ensure_page()
        return page.evaluate("""() => {
          const el = document.querySelector('cg-board') ||
                     document.querySelector('wc-chess-board') ||
                     document.querySelector('.board, #board');
          if (!el) return null;
          const r = el.getBoundingClientRect();
          if (!r.width) return null;
          const flipped = !!document.querySelector(
            '.orientation-black, .board.flipped') ||
            el.classList.contains('flipped');
          return {x: r.x, y: r.y, w: r.width, h: r.height, flipped};
        }""")

    def click_square(self, square: str) -> bool:
        page = self.ensure_page()
        box = self.board_box()
        if not box:
            self._log(f"Cannot click {square}: no board element found.")
            return False
        x, y = square_to_xy(square, box)
        page.mouse.click(x, y)
        page.wait_for_timeout(350)
        return True

    def drag_move(self, uci: str) -> bool:
        """Mouse down on from-square, glide, up on to-square. Fallback
        when click-click doesn't register (lichess drag mode)."""
        page = self.ensure_page()
        box = self.board_box()
        if not box:
            self._log(f"Cannot drag {uci}: no board element found.")
            return False
        x1, y1 = square_to_xy(uci[:2], box)
        x2, y2 = square_to_xy(uci[2:4], box)
        self._log(f"Dragging {uci[:2]} -> {uci[2:4]}")
        page.mouse.move(x1, y1)
        page.mouse.down()
        page.wait_for_timeout(200)
        page.mouse.move(x2, y2, steps=12)
        page.wait_for_timeout(200)
        page.mouse.up()
        page.wait_for_timeout(500)
        if len(uci) > 4:
            self.click_text("Queen", timeout_ms=1500)
        return True

    def play_move(self, uci: str) -> bool:
        ok = self.click_square(uci[:2]) and self.click_square(uci[2:4])
        if ok and len(uci) > 4:  # promotion: click queen choice if shown
            self.ensure_page().wait_for_timeout(600)
            self.click_text("Queen", timeout_ms=1500)
        return ok
