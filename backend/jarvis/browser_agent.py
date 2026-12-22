"""Headed browser automation via Playwright using the user's installed
Chrome/Edge (channel), falling back to bundled Chromium. Runs in a worker
thread; user watches and can take over. Never enters passwords/payment."""
from __future__ import annotations

import threading
import time


class BrowserAgent:
    def __init__(self, logger, hub=None):
        self.logger = logger
        self.hub = hub
        self._lock = threading.Lock()
        self._pw = None
        self._browser = None
        self._page = None
        self.cancelled = False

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

    def ensure_page(self):
        """Launch (once) a headed browser. Returns page or raises."""
        if self._page is not None:
            try:
                _ = self._page.url
                return self._page
            except Exception:
                self._page = None
        from playwright.sync_api import sync_playwright
        self._pw = sync_playwright().start()
        last_err = None
        for channel in ("chrome", "msedge", None):
            try:
                kwargs = {"headless": False, "args": ["--start-maximized"]}
                if channel:
                    kwargs["channel"] = channel
                self._browser = self._pw.chromium.launch(**kwargs)
                self._log(f"Browser launched ({channel or 'chromium'})")
                break
            except Exception as exc:  # noqa: BLE001
                last_err = exc
        if self._browser is None:
            raise RuntimeError(
                "Could not launch Chrome/Edge for automation. Install Google "
                f"Chrome, then try again. ({last_err})")
        context = self._browser.new_context(viewport=None)
        self._page = context.new_page()
        return self._page

    def goto(self, url: str, timeout_ms: int = 30000) -> str:
        page = self.ensure_page()
        self._log(f"Opening {url}")
        page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
        page.wait_for_timeout(1200)
        return page.url

    def click_text(self, *texts: str, timeout_ms: int = 4000) -> bool:
        page = self.ensure_page()
        for text in texts:
            for locator in (
                page.get_by_role("button", name=text),
                page.get_by_text(text, exact=False),
                page.locator(f"button:has-text('{text}')"),
                page.locator(f"a:has-text('{text}')"),
            ):
                try:
                    locator.first.click(timeout=timeout_ms)
                    self._log(f"Clicked '{text}'")
                    page.wait_for_timeout(1000)
                    return True
                except Exception:
                    continue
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

    def screenshot(self, path: str) -> bool:
        try:
            self.ensure_page().screenshot(path=path)
            return True
        except Exception:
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
        from lichess (cg-board) or chess.com (piece square-XX) DOM."""
        page = self.ensure_page()
        return page.evaluate("""() => {
          const out = [];
          const board = document.querySelector('cg-board');
          if (board) {
            const rect = board.getBoundingClientRect();
            const sq = rect.width / 8;
            const flipped = !!document.querySelector('.cg-wrap.orientation-black, cg-container.orientation-black');
            board.querySelectorAll('piece').forEach(p => {
              const cls = p.className || '';
              const m = cls.match(/(white|black)\\s+(king|queen|rook|bishop|knight|pawn)/);
              if (!m) return;
              const tr = p.style.transform || '';
              const tm = tr.match(/translate\\(([\\d.]+)px,\\s*([\\d.]+)px\\)/);
              let file, rank;
              if (tm) {
                file = Math.round(parseFloat(tm[1]) / sq);
                rank = Math.round(parseFloat(tm[2]) / sq);
              } else {
                const pr = p.getBoundingClientRect();
                file = Math.floor((pr.left - rect.left) / sq);
                rank = Math.floor((pr.top - rect.top) / sq);
              }
              if (flipped) { file = 7 - file; rank = 7 - rank; }
              out.push({color: m[1], type: m[2],
                        square: 'abcdefgh'[file] + (8 - rank)});
            });
            return out;
          }
          document.querySelectorAll('.piece').forEach(p => {
            const cls = typeof p.className === 'string' ? p.className : '';
            const pm = cls.match(/\\b([wb])([kqrbnp])\\b/);
            const sm = cls.match(/square-(\\d)(\\d)/);
            if (!pm || !sm) return;
            const types = {k:'king',q:'queen',r:'rook',b:'bishop',n:'knight',p:'pawn'};
            out.push({color: pm[1] === 'w' ? 'white' : 'black',
                      type: types[pm[2]],
                      square: 'abcdefgh'[parseInt(sm[1]) - 1] + sm[2]});
          });
          return out;
        }""")

    def click_square(self, square: str) -> bool:
        page = self.ensure_page()
        box = page.evaluate("""() => {
          const el = document.querySelector('cg-board') ||
                     document.querySelector('.board, #board, [class*=board]');
          if (!el) return null;
          const r = el.getBoundingClientRect();
          const flipped = !!document.querySelector('.orientation-black, .board.flipped');
          return {x: r.x, y: r.y, w: r.width, h: r.height, flipped};
        }""")
        if not box:
            return False
        file = ord(square[0]) - ord('a')
        rank = int(square[1])
        col = 7 - file if box["flipped"] else file
        row = rank - 1 if box["flipped"] else 8 - rank
        x = box["x"] + box["w"] * (col + 0.5) / 8
        y = box["y"] + box["h"] * (row + 0.5) / 8
        page.mouse.click(x, y)
        page.wait_for_timeout(350)
        return True

    def play_move(self, uci: str) -> bool:
        ok = self.click_square(uci[:2]) and self.click_square(uci[2:4])
        if ok and len(uci) > 4:  # promotion: click queen choice if shown
            self.ensure_page().wait_for_timeout(600)
            self.click_text("Queen", timeout_ms=1500)
        return ok
