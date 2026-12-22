"""v2.0.6: correction, chess engine, meeting parsing, lecture fallback."""
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

import chess  # noqa: E402

from jarvis.agent import (calendar_template_url, infer_opponent_move,  # noqa: E402
                         make_ics, parse_meeting, placement_to_board)
from jarvis.chess_engine import best_move, evaluate  # noqa: E402
from jarvis.correction import correct_transcript, looks_like_command  # noqa: E402
from jarvis.lecture import fallback_lecture, lecture_markdown  # noqa: E402


# -- correction ---------------------------------------------------------------
def test_correction_mishearings():
    assert correct_transcript("open grown")[0] == "open chrome"
    assert correct_transcript("play music on you tube")[0] == "play music on youtube"
    assert correct_transcript("open what's app")[0] == "open whatsapp"
    assert correct_transcript("open chess dot com")[0] == "open chess.com"
    assert correct_transcript("what is the whether today")[0] == "what is the weather today"


def test_correction_fuzzy_verb_and_target():
    out, changed, _ = correct_transcript("opn chrom")
    assert changed and out == "open chrome"
    out, changed, _ = correct_transcript("open chrome")
    assert not changed


def test_correction_never_changes_exact_contact():
    cfg = {"contacts": [{"name": "Ahmed", "phone": "+92"}]}
    out, _, sensitive = correct_transcript("call Ahmed", cfg)
    assert "ahmed" in out.lower() and not sensitive


def test_looks_like_command():
    assert looks_like_command("open chrome")
    assert looks_like_command("setup meeting with Ahmed")
    assert not looks_like_command("banana hammock purple")


# -- chess ----------------------------------------------------------------------
def test_engine_legal_moves_sample_fens():
    fens = [chess.STARTING_FEN,
            "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3",
            "8/5k2/3p4/1p1Pp2p/pP2Pp1P/P4P1K/8/8 b - - 0 1",
            "r3k2r/pp1bppbp/2np1np1/8/3NP3/2N1BP2/PPP3PP/R3KB1R w KQkq - 0 1"]
    for fen in fens:
        board = chess.Board(fen)
        move = best_move(board, depth=2)
        assert move is not None and move in board.legal_moves


def test_engine_takes_free_queen():
    board = chess.Board("4k3/8/8/3q4/4P3/8/8/4K3 w - - 0 1")
    move = best_move(board, depth=2)
    assert move.uci() == "e4d5"


def test_engine_mate_in_one():
    board = chess.Board("6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1")
    move = best_move(board, depth=2)
    board.push(move)
    assert board.is_checkmate()


def test_infer_opponent_move_from_dom_pieces():
    board = chess.Board()
    board.push_uci("e2e4")
    pieces = []
    names = {chess.PAWN: "pawn", chess.KNIGHT: "knight", chess.BISHOP: "bishop",
             chess.ROOK: "rook", chess.QUEEN: "queen", chess.KING: "king"}
    # Bot replies e7e5
    after = board.copy()
    after.push_uci("e7e5")
    for square, piece in after.piece_map().items():
        pieces.append({"color": "white" if piece.color else "black",
                       "type": names[piece.piece_type],
                       "square": chess.square_name(square)})
    move = infer_opponent_move(board, pieces)
    assert move is not None and move.uci() == "e7e5"
    assert placement_to_board(pieces).board_fen() == after.board_fen()


# -- meeting ---------------------------------------------------------------------
def test_parse_meeting_tomorrow_5pm():
    now = datetime(2026, 12, 23, 10, 0, tzinfo=timezone.utc).astimezone()
    parsed = parse_meeting("setup meeting with Ahmed tomorrow at 5pm about admissions", now=now)
    assert parsed["who"] == "ahmed"
    assert parsed["topic"] == "admissions"
    assert parsed["when"].day == 24 and parsed["when"].hour == 17


def test_parse_meeting_weekday_and_ics():
    now = datetime(2026, 12, 23, 10, 0, tzinfo=timezone.utc).astimezone()  # Wednesday
    parsed = parse_meeting("schedule meeting with Fatima friday at 11am about fees", now=now)
    assert parsed["when"].weekday() == 4 and parsed["when"].hour == 11
    ics = make_ics("Meeting with Fatima", parsed["when"], 60, "fees", "f@example.com")
    assert "BEGIN:VCALENDAR" in ics and "ATTENDEE" in ics and "VALARM" in ics
    url = calendar_template_url("Meeting", parsed["when"], 60, "fees", "f@example.com")
    assert "calendar.google.com" in url and "add=f%40example.com" in url


# -- lecture -----------------------------------------------------------------------
def test_fallback_lecture_structure():
    lecture = fallback_lecture("digital marketing", "beginner")
    assert lecture["objectives"] and lecture["sections"] and len(lecture["quiz"]) == 3
    md = lecture_markdown(lecture)
    assert "# Lecture: digital marketing" in md and "## Quiz" in md
