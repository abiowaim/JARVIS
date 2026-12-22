"""Built-in chess engine: alpha-beta minimax + piece-square tables.
Uses python-chess for legal move generation. Plays a decent club-beginner
game vs low-level bots; if a Stockfish binary is present in
data_dir/tools/, it is used instead (UCI)."""
from __future__ import annotations

import subprocess
from pathlib import Path

import chess

VALUES = {chess.PAWN: 100, chess.KNIGHT: 320, chess.BISHOP: 330,
          chess.ROOK: 500, chess.QUEEN: 900, chess.KING: 20000}
PST = {
    chess.PAWN: [0,0,0,0,0,0,0,0, 5,10,10,-20,-20,10,10,5, 5,-5,-10,0,0,-10,-5,5,
                 0,0,0,20,20,0,0,0, 5,5,10,25,25,10,5,5, 10,10,20,30,30,20,10,10,
                 50,50,50,50,50,50,50,50, 0,0,0,0,0,0,0,0],
    chess.KNIGHT: [-50,-40,-30,-30,-30,-30,-40,-50, -40,-20,0,5,5,0,-20,-40,
                   -30,5,10,15,15,10,5,-30, -30,0,15,20,20,15,0,-30,
                   -30,5,15,20,20,15,5,-30, -30,0,10,15,15,10,0,-30,
                   -40,-20,0,0,0,0,-20,-40, -50,-40,-30,-30,-30,-30,-40,-50],
    chess.BISHOP: [-20,-10,-10,-10,-10,-10,-10,-20, -10,5,0,0,0,0,5,-10,
                   -10,10,10,10,10,10,10,-10, -10,0,10,10,10,10,0,-10,
                   -10,5,5,10,10,5,5,-10, -10,0,5,10,10,5,0,-10,
                   -10,0,0,0,0,0,0,-10, -20,-10,-10,-10,-10,-10,-10,-20],
    chess.ROOK: [0,0,0,5,5,0,0,0, -5,0,0,0,0,0,0,-5, -5,0,0,0,0,0,0,-5,
                 -5,0,0,0,0,0,0,-5, -5,0,0,0,0,0,0,-5, -5,0,0,0,0,0,0,-5,
                 5,10,10,10,10,10,10,5, 0,0,0,5,5,0,0,0],
    chess.QUEEN: [-20,-10,-10,-5,-5,-10,-10,-20, -10,0,6,0,0,6,0,-10,
                  -10,5,5,5,5,5,5,-10, 0,0,5,5,5,5,0,-5,
                  -5,0,5,5,5,5,0,-5, -10,0,5,5,5,5,0,-10,
                  -10,0,0,0,0,0,0,-10, -20,-10,-10,-5,-5,-10,-10,-20],
    chess.KING: [20,30,10,0,0,10,30,20, 20,20,0,0,0,0,20,20,
                 -10,-20,-20,-20,-20,-20,-20,-10, -20,-30,-30,-40,-40,-30,-30,-20,
                 -30,-40,-40,-50,-50,-40,-40,-30, -30,-40,-40,-50,-50,-40,-40,-30,
                 -30,-40,-40,-50,-50,-40,-40,-30, -30,-40,-40,-50,-50,-40,-40,-30],
}


def evaluate(board: chess.Board) -> int:
    if board.is_checkmate():
        return -100000 if board.turn == chess.WHITE else 100000
    if board.is_stalemate() or board.is_insufficient_material():
        return 0
    score = 0
    for square, piece in board.piece_map().items():
        table = PST[piece.piece_type]
        idx = square if piece.color == chess.WHITE else chess.square_mirror(square)
        value = VALUES[piece.piece_type] + table[idx]
        score += value if piece.color == chess.WHITE else -value
    return score


def _ordered(board: chess.Board):
    def key(move):
        score = 0
        if board.is_capture(move):
            victim = board.piece_at(move.to_square)
            score += 10 * VALUES[victim.piece_type] if victim else 0
        if move.promotion:
            score += VALUES[move.promotion]
        return -score
    return sorted(board.legal_moves, key=key)


def _search(board: chess.Board, depth: int, alpha: int, beta: int) -> int:
    if depth == 0 or board.is_game_over():
        return evaluate(board)
    if board.turn == chess.WHITE:
        best = -10**9
        for move in _ordered(board):
            board.push(move)
            best = max(best, _search(board, depth - 1, alpha, beta))
            board.pop()
            alpha = max(alpha, best)
            if beta <= alpha:
                break
        return best
    best = 10**9
    for move in _ordered(board):
        board.push(move)
        best = min(best, _search(board, depth - 1, alpha, beta))
        board.pop()
        beta = min(beta, best)
        if beta <= alpha:
            break
    return best


def best_move(board: chess.Board, depth: int = 3) -> chess.Move | None:
    moves = _ordered(board)
    if not moves:
        return None
    maximizing = board.turn == chess.WHITE
    best, best_score = moves[0], (-10**9 if maximizing else 10**9)
    alpha, beta = -10**9, 10**9
    for move in moves:
        board.push(move)
        score = _search(board, depth - 1, alpha, beta)
        board.pop()
        if maximizing and score > best_score:
            best, best_score, alpha = move, score, max(alpha, score)
        if not maximizing and score < best_score:
            best, best_score, beta = move, score, min(beta, score)
    return best


def stockfish_move(board: chess.Board, data_dir: Path, movetime_ms: int = 800) -> chess.Move | None:
    """Use a user-provided Stockfish binary if present (data_dir/tools/)."""
    tools = Path(data_dir) / "tools"
    binary = next((p for p in tools.glob("stockfish*") if p.is_file()), None) if tools.exists() else None
    if not binary:
        return None
    try:
        proc = subprocess.run(
            [str(binary)], input=f"position fen {board.fen()}\ngo movetime {movetime_ms}\nquit\n",
            capture_output=True, text=True, timeout=15)
        for line in proc.stdout.splitlines():
            if line.startswith("bestmove"):
                return chess.Move.from_uci(line.split()[1])
    except Exception:  # noqa: BLE001
        return None
    return None


def choose_move(board: chess.Board, data_dir: Path | None = None, depth: int = 3) -> chess.Move | None:
    if data_dir is not None:
        move = stockfish_move(board, data_dir)
        if move and move in board.legal_moves:
            return move
    return best_move(board, depth=depth)


def describe_move(board: chess.Board, move: chess.Move) -> str:
    return board.san(move)
