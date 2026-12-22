"""Chess board parsing / coordinates / browser-launch helpers.
Pure fixtures only — no real browser is launched."""
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from jarvis.browser_agent import (  # noqa: E402
    BrowserAgent, find_installed_browsers, parse_chesscom_classes,
    parse_lichess_pieces, square_to_xy, windows_browser_candidates)


# -- chess.com class strings -------------------------------------------------

def test_chesscom_classes_basic():
    pieces = parse_chesscom_classes([
        "piece wp square-52",      # white pawn e2
        "piece bk square-85",      # black king h5
        "piece wq square-41",      # white queen d1
        "piece bn square-78",      # black knight g8
    ])
    assert pieces == [
        {"color": "white", "type": "pawn", "square": "e2"},
        {"color": "black", "type": "king", "square": "h5"},
        {"color": "white", "type": "queen", "square": "d1"},
        {"color": "black", "type": "knight", "square": "g8"},
    ]


def test_chesscom_classes_junk_skipped():
    assert parse_chesscom_classes([
        "highlight square-52",     # no piece code
        "piece wp",                # no square
        "piece wp square-99",      # out of range
        "piece wp square-50",      # rank 0 invalid
        "", None, 42,              # junk types
        "piece br square-18 extra classes",
    ]) == [{"color": "black", "type": "rook", "square": "a8"}]
    assert parse_chesscom_classes([]) == []
    assert parse_chesscom_classes(None) == []


def test_chesscom_full_start_position():
    classes = []
    back = "rnbqkbnr"
    for i, code in enumerate(back, 1):
        classes.append(f"piece b{code} square-{i}8")
        classes.append(f"piece bp square-{i}7")
        classes.append(f"piece wp square-{i}2")
        classes.append(f"piece w{code} square-{i}1")
    pieces = parse_chesscom_classes(classes)
    assert len(pieces) == 32
    assert {"color": "white", "type": "king", "square": "e1"} in pieces
    assert {"color": "black", "type": "queen", "square": "d8"} in pieces


# -- lichess raw data ----------------------------------------------------------

BOARD = {"x": 100, "y": 50, "w": 800, "h": 800}  # 100px squares


def _lichess_raw(flipped=False):
    # White king e1: col 4, row 7 (unflipped) -> translate(400px, 700px)
    # Black pawn e7: col 4, row 1 -> left/top fallback
    return {"flipped": flipped, "board": BOARD, "pieces": [
        {"cls": "white king", "transform": "translate(400px, 700px)",
         "left": 400, "top": 700},
        {"cls": "black pawn", "transform": "", "left": 400, "top": 100},
        {"cls": "ghost", "transform": "translate(0px, 0px)", "left": 0, "top": 0},
        {"cls": "white queen", "transform": "translate(9999px, 0px)",
         "left": 9999, "top": 0},  # off-board: skipped
    ]}


def test_lichess_pieces_transform_and_left_top():
    assert parse_lichess_pieces(_lichess_raw()) == [
        {"color": "white", "type": "king", "square": "e1"},
        {"color": "black", "type": "pawn", "square": "e7"},
    ]


def test_lichess_pieces_flipped():
    # Same pixels, board flipped: e1 pixel is now d8, e7 pixel is d2.
    assert parse_lichess_pieces(_lichess_raw(flipped=True)) == [
        {"color": "white", "type": "king", "square": "d8"},
        {"color": "black", "type": "pawn", "square": "d2"},
    ]


def test_lichess_pieces_bare_list_and_explicit():
    pieces = parse_lichess_pieces([
        {"cls": "black knight", "col": 6, "row": 0},
        {"color": "white", "type": "rook", "square": "a1"},
        {"cls": "white pawn", "board_width": 640,
         "transform": "translate(320px, 480px)"},  # 80px sq -> e2
        {"nonsense": True}, "junk", None,
    ])
    assert pieces == [
        {"color": "black", "type": "knight", "square": "g8"},
        {"color": "white", "type": "rook", "square": "a1"},
        {"color": "white", "type": "pawn", "square": "e2"},
    ]
    assert parse_lichess_pieces(None) == []
    assert parse_lichess_pieces({}) == []


# -- square_to_xy ---------------------------------------------------------------

def test_square_to_xy_corners_and_centre():
    assert square_to_xy("a8", BOARD) == (150.0, 100.0)
    assert square_to_xy("h1", BOARD) == (850.0, 800.0)
    assert square_to_xy("e2", BOARD) == (550.0, 700.0)
    assert square_to_xy("e4", BOARD) == (550.0, 500.0)


def test_square_to_xy_flipped():
    assert square_to_xy("a8", BOARD, flipped=True) == (850.0, 800.0)
    assert square_to_xy("h1", BOARD, flipped=True) == (150.0, 100.0)
    # flipped=None reads the flag from the box
    assert square_to_xy("a8", {**BOARD, "flipped": True}) == (850.0, 800.0)


def test_square_to_xy_aliases_and_roundtrip():
    box = {"left": 0, "top": 0, "width": 640, "height": 640}
    x, y = square_to_xy("c6", box)
    assert (x, y) == (200.0, 200.0)
    # Every square maps inside the board, both orientations.
    for flipped in (False, True):
        for f in "abcdefgh":
            for r in "12345678":
                x, y = square_to_xy(f + r, BOARD, flipped=flipped)
                assert BOARD["x"] < x < BOARD["x"] + BOARD["w"]
                assert BOARD["y"] < y < BOARD["y"] + BOARD["h"]


# -- Windows browser discovery ---------------------------------------------------

ENV = {"ProgramFiles": r"C:\Program Files",
       "ProgramFiles(x86)": r"C:\Program Files (x86)",
       "LOCALAPPDATA": r"C:\Users\Adnan\AppData\Local"}


def test_windows_browser_candidates_order_and_paths():
    cands = windows_browser_candidates(ENV)
    assert cands[0] == ("Chrome",
                        r"C:\Program Files\Google\Chrome\Application\chrome.exe")
    assert ("Chrome", r"C:\Users\Adnan\AppData\Local\Google\Chrome"
                      r"\Application\chrome.exe") in cands
    assert ("Edge", r"C:\Program Files (x86)\Microsoft\Edge"
                    r"\Application\msedge.exe") in cands
    # All Chrome candidates come before any Edge candidate.
    labels = [label for label, _ in cands]
    assert labels == sorted(labels, key=lambda s: s != "Chrome")
    assert windows_browser_candidates({}) == []


def test_find_installed_browsers_filters_missing():
    existing = {r"C:\Users\Adnan\AppData\Local\Google\Chrome"
                r"\Application\chrome.exe"}
    found = find_installed_browsers(ENV, exists=lambda p: p in existing)
    assert found == [("Chrome", next(iter(existing)))]


# -- launch failure logging / actionable error (fake Playwright) -----------------

class _FakeHub:
    def __init__(self):
        self.messages = []

    def publish(self, kind, payload):
        self.messages.append(payload.get("message", ""))


class _FakeChromium:
    def __init__(self, fail_labels):
        self.fail_labels = fail_labels
        self.tried = []

    def launch(self, **kwargs):
        label = kwargs.get("channel") or kwargs.get("executable_path") or "bundled"
        self.tried.append(label)
        if label in self.fail_labels:
            raise RuntimeError(f"Executable doesn't exist at {label}")
        return object()  # never reached in the all-fail test


class _FakePW:
    def __init__(self, chromium):
        self.chromium = chromium


def test_ensure_page_logs_each_attempt_and_actionable_error(monkeypatch):
    hub = _FakeHub()
    agent = BrowserAgent(logging.getLogger("test"), hub)
    chromium = _FakeChromium({"chrome", "msedge", "bundled"})
    agent._pw = _FakePW(chromium)
    agent._install_attempted = True  # don't actually download in tests
    monkeypatch.setattr("jarvis.browser_agent.os.name", "posix")
    # Playwright may not be installed in the test venv; ensure_page only
    # needs the import to succeed since _pw is already set.
    import types
    fake_pw = types.ModuleType("playwright")
    fake_sync = types.ModuleType("playwright.sync_api")
    fake_sync.sync_playwright = lambda: None
    monkeypatch.setitem(sys.modules, "playwright", fake_pw)
    monkeypatch.setitem(sys.modules, "playwright.sync_api", fake_sync)
    try:
        agent.ensure_page()
        raise AssertionError("expected RuntimeError")
    except RuntimeError as exc:
        msg = str(exc)
    assert chromium.tried == ["chrome", "msedge", "bundled"]
    assert "step 'launch browser' failed" in msg
    assert "https://www.google.com/chrome/" in msg
    joined = "\n".join(hub.messages)
    for label in ("channel=chrome", "channel=msedge", "bundled Chromium"):
        assert f"Trying to launch browser via" in joined and label in joined
    assert joined.count("failed:") >= 3  # every failure reason logged
