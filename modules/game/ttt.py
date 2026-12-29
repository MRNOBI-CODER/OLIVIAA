"""OLIVIA Live-Board Tic-Tac-Toe Engine (Pure Python — Zero Dependencies).

Supports:
- 1v1 PvP (Group or DM) & Play vs Olivia AI (Easy / Medium / Hard Unbeatable Minimax)
- Session score tracking across Play Again rematches
- Winning line detection for neon strike-through rendering
- Optional Wallet Bet Mode (100% refund on Draw/Cancel)
"""

from __future__ import annotations

import random
import time
from dataclasses import dataclass, field

WIN_LINES: tuple[tuple[int, int, int], ...] = (
    (0, 1, 2),
    (3, 4, 5),
    (6, 7, 8),
    (0, 3, 6),
    (1, 4, 7),
    (2, 5, 8),
    (0, 4, 8),
    (2, 4, 6),
)


def check_board(board: list[str]) -> tuple[str, tuple[int, int, int] | None]:
    """Return (winner, win_line). winner is 'X', 'O', 'draw', or ''."""
    for a, b, c in WIN_LINES:
        if board[a] and board[a] == board[b] == board[c]:
            return board[a], (a, b, c)
    if all(cell != "" for cell in board):
        return "draw", None
    return "", None


def _minimax(board: list[str], is_maximizing: bool, ai_mark: str, human_mark: str, depth: int) -> int:
    winner, _ = check_board(board)
    if winner == ai_mark:
        return 10 - depth
    if winner == human_mark:
        return depth - 10
    if winner == "draw":
        return 0

    if is_maximizing:
        best = -100
        for i in range(9):
            if not board[i]:
                board[i] = ai_mark
                best = max(best, _minimax(board, False, ai_mark, human_mark, depth + 1))
                board[i] = ""
        return best
    else:
        best = 100
        for i in range(9):
            if not board[i]:
                board[i] = human_mark
                best = min(best, _minimax(board, True, ai_mark, human_mark, depth + 1))
                board[i] = ""
        return best


def choose_bot_move(board: list[str], difficulty: str = "hard", ai_mark: str = "O") -> int | None:
    empty = [i for i, c in enumerate(board) if not c]
    if not empty:
        return None
    human_mark = "X" if ai_mark == "O" else "O"

    # Fast opening book on completely empty or 1-move board
    if len(empty) == 9:
        return random.choice([0, 2, 4, 6, 8])

    if difficulty == "easy":
        if random.random() < 0.65:
            return random.choice(empty)

    # Check immediate win
    for idx in empty:
        board[idx] = ai_mark
        w, _ = check_board(board)
        board[idx] = ""
        if w == ai_mark:
            return idx

    # Check immediate block
    for idx in empty:
        board[idx] = human_mark
        w, _ = check_board(board)
        board[idx] = ""
        if w == human_mark:
            return idx

    if difficulty == "medium":
        if 4 in empty and random.random() < 0.6:
            return 4
        return random.choice(empty)

    if difficulty == "easy":
        return random.choice(empty)

    # Hard: full unbeatable Minimax
    best_score = -100
    best_moves: list[int] = []
    for idx in empty:
        board[idx] = ai_mark
        score = _minimax(board, False, ai_mark, human_mark, 0)
        board[idx] = ""
        if score > best_score:
            best_score = score
            best_moves = [idx]
        elif score == best_score:
            best_moves.append(idx)
    return random.choice(best_moves) if best_moves else random.choice(empty)


@dataclass
class TTTGame:
    chat_id: int
    x_id: int
    x_name: str
    o_id: int = 0
    o_name: str = "Olivia AI"
    mode: str = "bot"            # "bot" | "pvp"
    difficulty: str = "hard"     # "easy" | "medium" | "hard"
    status: str = "playing"      # "waiting" | "playing" | "finished"
    board: list[str] = field(default_factory=lambda: [""] * 9)
    turn: str = "X"
    winner: str = ""             # "" | "X" | "O" | "draw"
    win_line: tuple[int, int, int] | None = None
    score_x: int = 0
    score_o: int = 0
    draws: int = 0
    bet_cents: int = 0
    message_id: int | None = None
    created_at: float = field(default_factory=time.time)

    def reset_round(self, swap_starter: bool = False) -> None:
        self.board = [""] * 9
        self.winner = ""
        self.win_line = None
        self.status = "playing"
        self.turn = "O" if (swap_starter and self.mode == "pvp") else "X"

    def play_move(self, cell: int, mark: str) -> bool:
        if self.status != "playing" or not (0 <= cell < 9) or self.board[cell] or self.turn != mark:
            return False
        self.board[cell] = mark
        w, line = check_board(self.board)
        if w:
            self.status = "finished"
            self.winner = w
            self.win_line = line
            if w == "X":
                self.score_x += 1
            elif w == "O":
                self.score_o += 1
            else:
                self.draws += 1
        else:
            self.turn = "O" if mark == "X" else "X"
        return True


class TTTManager:
    def __init__(self) -> None:
        self.games: dict[int, TTTGame] = {}

    def get(self, chat_id: int) -> TTTGame | None:
        return self.games.get(chat_id)

    def create(
        self,
        chat_id: int,
        x_id: int,
        x_name: str,
        mode: str = "bot",
        difficulty: str = "hard",
        bet_cents: int = 0,
    ) -> TTTGame:
        status = "waiting" if mode == "pvp" else "playing"
        o_name = "Waiting for Player..." if mode == "pvp" else "Olivia AI"
        g = TTTGame(
            chat_id=chat_id,
            x_id=x_id,
            x_name=x_name,
            o_id=0,
            o_name=o_name,
            mode=mode,
            difficulty=difficulty,
            status=status,
            bet_cents=bet_cents,
        )
        self.games[chat_id] = g
        return g

    def end(self, chat_id: int) -> TTTGame | None:
        return self.games.pop(chat_id, None)
