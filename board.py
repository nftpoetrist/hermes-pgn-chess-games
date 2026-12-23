"""The rules of chess, enough to play through a game's moves: positions, legal moves, SAN moves and FEN.

Squares are numbered 0 (a1) to 63 (h8). White pieces are upper case (PNBRQK), black pieces lower case.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
FILES = "abcdefgh"
KNIGHT = ((1, 2), (2, 1), (2, -1), (1, -2), (-1, -2), (-2, -1), (-2, 1), (-1, 2))
KING = ((1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1))
ROOK = ((1, 0), (0, 1), (-1, 0), (0, -1))
BISHOP = ((1, 1), (-1, 1), (-1, -1), (1, -1))
_SAN = re.compile(r"([NBRQK])?([a-h])?([1-8])?x?([a-h][1-8])(?:=?([NBRQnbrq]))?")
_CASTLE = {"K": (4, 6, 7, 5), "Q": (4, 2, 0, 3)}  # king from, king to, rook from, rook to (white; +56 for black)


class IllegalMove(ValueError):
    """A move that is not legal, or not understood, in the position."""


class BadPosition(ValueError):
    """A FEN that does not describe a position."""


def square(name: str) -> int:
    return FILES.index(name[0]) + 8 * (int(name[1]) - 1)


def name(sq: int) -> str:
    return FILES[sq % 8] + str(sq // 8 + 1)


def _step(sq: int, df: int, dr: int) -> int | None:
    f, r = sq % 8 + df, sq // 8 + dr
    return f + 8 * r if 0 <= f < 8 and 0 <= r < 8 else None


def _white(piece: str) -> bool:
    return piece.isupper()


@dataclass
class Move:
    start: int
    end: int
    promotion: str = ""  # upper-case piece letter
    castle: str = ""  # "K" or "Q"


@dataclass
class Position:
    pieces: dict[int, str] = field(default_factory=dict)
    white: bool = True  # to move
    castling: str = "KQkq"
    ep: int | None = None  # the square a pawn just skipped
    halfmove: int = 0
    fullmove: int = 1

    @classmethod
    def from_fen(cls, fen: str) -> Position:
        parts = fen.split()
        if len(parts) < 4 or len(parts) > 6:
            raise BadPosition(f"not a FEN: {fen[:100]!r}")
        rows = parts[0].split("/")
        if len(rows) != 8:
            raise BadPosition("a FEN board needs 8 ranks")
        pieces: dict[int, str] = {}
        for rank, row in zip(range(7, -1, -1), rows):
            file = 0
            for char in row:
                if char in "12345678":
                    file += int(char)
                elif char in "PNBRQKpnbrqk" and file < 8:
                    pieces[file + 8 * rank] = char
                    file += 1
                else:
                    raise BadPosition(f"bad rank in FEN: {row!r}")
            if file != 8:
                raise BadPosition(f"a FEN rank needs 8 squares: {row!r}")
        if sorted(p for p in pieces.values() if p in "Kk") != ["K", "k"]:
            raise BadPosition("a position needs one king of each colour")
        if parts[1] not in ("w", "b") or not re.fullmatch(r"-|K?Q?k?q?", parts[2]) or not re.fullmatch(
                r"-|[a-h][36]", parts[3]):
            raise BadPosition(f"bad side, castling or en passant field in FEN: {fen[:100]!r}")
        numbers = parts[4:]
        if not all(n.isdigit() for n in numbers):
            raise BadPosition("bad move counters in FEN")
        position = cls(pieces, parts[1] == "w", "" if parts[2] == "-" else parts[2],
                       None if parts[3] == "-" else square(parts[3]),
                       int(numbers[0]) if numbers else 0, max(1, int(numbers[1])) if len(numbers) > 1 else 1)
        # Keep only the castling rights the pieces still allow (as python-chess and Lichess do).
        position.castling = "".join(right for right in position.castling if position._castling_possible(right))
        if position.ep is not None and not position._ep_possible():
            position.ep = None
        return position

    def copy(self) -> Position:
        return Position(dict(self.pieces), self.white, self.castling, self.ep, self.halfmove, self.fullmove)

    def _ep_possible(self) -> bool:
        """Whether a pawn of the side that just moved can have skipped the en passant square."""
        ep, step = self.ep, (8 if self.white else -8)  # from the square towards the pawn that moved
        return (ep // 8 == (5 if self.white else 2) and ep not in self.pieces and ep + step not in self.pieces
                and self.pieces.get(ep - step) == ("p" if self.white else "P"))

    def _castling_possible(self, right: str) -> bool:
        offset = 0 if right.isupper() else 56
        king, _, rook, _ = _CASTLE[right.upper()]
        own = str.upper if right.isupper() else str.lower
        return self.pieces.get(king + offset) == own("K") and self.pieces.get(rook + offset) == own("R")

    # --- Attacks and moves ---------------------------------------------------------------------------------

    def attacked(self, sq: int, by_white: bool) -> bool:
        def piece(letter: str) -> str:
            return letter if by_white else letter.lower()
        for df, dr in KNIGHT:
            t = _step(sq, df, dr)
            if t is not None and self.pieces.get(t) == piece("N"):
                return True
        for df, dr in KING:
            t = _step(sq, df, dr)
            if t is not None and self.pieces.get(t) == piece("K"):
                return True
        dr = -1 if by_white else 1  # a white pawn attacks from the rank below
        for df in (-1, 1):
            t = _step(sq, df, dr)
            if t is not None and self.pieces.get(t) == piece("P"):
                return True
        for directions, sliders in ((ROOK, (piece("R"), piece("Q"))), (BISHOP, (piece("B"), piece("Q")))):
            for df, dr in directions:
                t = _step(sq, df, dr)
                while t is not None:
                    found = self.pieces.get(t)
                    if found:
                        if found in sliders:
                            return True
                        break
                    t = _step(t, df, dr)
        return False

    def king(self, white: bool) -> int:
        return next(sq for sq, p in self.pieces.items() if p == ("K" if white else "k"))

    def in_check(self) -> bool:
        return self.attacked(self.king(self.white), not self.white)

    def _pseudo(self, start: int) -> list[Move]:
        """The moves of the piece on *start* by how it moves, without asking whether its king is safe."""
        piece = self.pieces[start]
        kind, white = piece.upper(), _white(piece)
        out: list[Move] = []

        def free_or_enemy(t: int) -> bool:
            other = self.pieces.get(t)
            return other is None or _white(other) != white

        if kind == "P":
            forward = 1 if white else -1
            last = 7 if white else 0
            promotions = ("Q", "R", "B", "N")
            one = _step(start, 0, forward)
            targets = []
            if one is not None and one not in self.pieces:
                targets.append(one)
                two = _step(one, 0, forward)
                if start // 8 == (1 if white else 6) and two is not None and two not in self.pieces:
                    targets.append(two)
            for df in (-1, 1):
                t = _step(start, df, forward)
                if t is not None and ((t in self.pieces and _white(self.pieces[t]) != white) or t == self.ep):
                    targets.append(t)
            for t in targets:
                out.extend([Move(start, t, p) for p in promotions] if t // 8 == last else [Move(start, t)])
        elif kind in "NK":
            for df, dr in (KNIGHT if kind == "N" else KING):
                t = _step(start, df, dr)
                if t is not None and free_or_enemy(t):
                    out.append(Move(start, t))
            if kind == "K":
                out.extend(self._castles(white))
        else:
            directions = {"R": ROOK, "B": BISHOP, "Q": ROOK + BISHOP}[kind]
            for df, dr in directions:
                t = _step(start, df, dr)
                while t is not None:
                    if t in self.pieces:
                        if _white(self.pieces[t]) != white:
                            out.append(Move(start, t))
                        break
                    out.append(Move(start, t))
                    t = _step(t, df, dr)
        return out

    def _castles(self, white: bool) -> list[Move]:
        out = []
        offset = 0 if white else 56
        for side in "KQ":
            right = side if white else side.lower()
            if right not in self.castling:
                continue
            king, king_to, rook, rook_to = (s + offset for s in _CASTLE[side])
            between = range(min(king, rook) + 1, max(king, rook))
            if any(sq in self.pieces for sq in between):
                continue
            path = range(min(king, king_to), max(king, king_to) + 1)  # the king may not pass an attacked square
            if any(self.attacked(sq, not white) for sq in path):
                continue
            out.append(Move(king, king_to, castle=side))
        return out

    def play(self, move: Move) -> Position:
        """The position after *move*, which is not checked."""
        after = self.copy()
        piece = after.pieces.pop(move.start)
        captured = after.pieces.pop(move.end, None)
        if piece.upper() == "P" and move.end == self.ep:
            captured = after.pieces.pop(move.end + (-8 if self.white else 8), None)
        if move.castle:
            offset = 0 if self.white else 56
            _, _, rook, rook_to = _CASTLE[move.castle]
            after.pieces[rook_to + offset] = after.pieces.pop(rook + offset)
        after.pieces[move.end] = (move.promotion if self.white else move.promotion.lower()) if move.promotion else piece
        after.ep = (move.start + move.end) // 2 if piece.upper() == "P" and abs(move.end - move.start) == 16 else None
        lost = set()
        for sq in (move.start, move.end):
            lost |= {"K": {"K", "Q"}, "k": {"k", "q"}}.get(self.pieces.get(sq, ""), set())
            lost |= {0: {"Q"}, 7: {"K"}, 56: {"q"}, 63: {"k"}}.get(sq, set())
        after.castling = "".join(c for c in after.castling if c not in lost)
        after.halfmove = 0 if piece.upper() == "P" or captured else self.halfmove + 1
        after.fullmove = self.fullmove + (0 if self.white else 1)
        after.white = not self.white
        return after

    def legal(self, move: Move) -> bool:
        after = self.play(move)
        return not after.attacked(after.king(self.white), not self.white)

    def legal_moves(self) -> list[Move]:
        own = [sq for sq, p in self.pieces.items() if _white(p) == self.white]
        return [m for sq in sorted(own) for m in self._pseudo(sq) if self.legal(m)]

    # --- SAN ------------------------------------------------------------------------------------------------

    def parse_san(self, san: str) -> Move:
        """The move a SAN token names (e4, Nbd7, exd5, e8=Q, O-O; also long algebraic such as e2e4)."""
        text = san.rstrip("+#!?")
        if text in ("O-O", "0-0", "O-O-O", "0-0-0"):
            side = "K" if len(text) == 3 else "Q"
            for move in self._castles(self.white):
                if move.castle == side and self.legal(move):
                    return move
            raise IllegalMove(f"{san}: castling is not legal here")
        found = _SAN.fullmatch(text)
        if not found:
            raise IllegalMove(f"{san}: not a move")
        kind, from_file, from_rank, target, promotion = found.groups()
        end = square(target)
        promotion = (promotion or "").upper()
        if not kind and from_file and from_rank:  # long algebraic: e2e4, g1f3
            start = square(from_file + from_rank)
            if start not in self.pieces:
                raise IllegalMove(f"{san}: no piece on {from_file}{from_rank}")
            kind = self.pieces[start].upper()
        kind = kind or "P"
        own = kind if self.white else kind.lower()
        candidates = []
        for start, piece in self.pieces.items():
            if piece != own or (from_file and FILES[start % 8] != from_file) or (
                    from_rank and str(start // 8 + 1) != from_rank):
                continue
            for move in self._pseudo(start):
                # Castling written as a king move (Kg1, e1g1) is found here too.
                if move.end == end and move.promotion == promotion and self.legal(move):
                    candidates.append(move)
        if len(candidates) == 1:
            return candidates[0]
        raise IllegalMove(f"{san}: {'ambiguous' if candidates else 'not legal'} here")

    def san(self, move: Move) -> str:
        """The SAN of a legal move."""
        if move.castle:
            text = "O-O" if move.castle == "K" else "O-O-O"
        else:
            piece = self.pieces[move.start].upper()
            capture = move.end in self.pieces or (piece == "P" and move.end == self.ep)
            if piece == "P":
                text = (FILES[move.start % 8] + "x" if capture else "") + name(move.end)
                text += f"={move.promotion}" if move.promotion else ""
            else:
                rivals = [m for m in self.legal_moves() if m.end == move.end and m.start != move.start
                          and self.pieces[m.start] == self.pieces[move.start]]
                hint = ""
                if rivals:
                    if all(m.start % 8 != move.start % 8 for m in rivals):
                        hint = FILES[move.start % 8]
                    elif all(m.start // 8 != move.start // 8 for m in rivals):
                        hint = str(move.start // 8 + 1)
                    else:
                        hint = name(move.start)
                text = piece + hint + ("x" if capture else "") + name(move.end)
        after = self.play(move)
        if after.in_check():
            text += "#" if not after.legal_moves() else "+"
        return text

    # --- FEN and pictures -----------------------------------------------------------------------------------

    def fen(self) -> str:
        rows = []
        for rank in range(7, -1, -1):
            row, empty = "", 0
            for file in range(8):
                piece = self.pieces.get(file + 8 * rank)
                if piece:
                    row += (str(empty) if empty else "") + piece
                    empty = 0
                else:
                    empty += 1
            rows.append(row + (str(empty) if empty else ""))
        # The en passant square is written only when a pawn can take there (as python-chess and Lichess do).
        ep = "-"
        if self.ep is not None and any(m.end == self.ep and self.pieces[m.start].upper() == "P"
                                       for m in self.legal_moves()):
            ep = name(self.ep)
        return f"{'/'.join(rows)} {'w' if self.white else 'b'} {self.castling or '-'} {ep} {self.halfmove} {self.fullmove}"

    def picture(self) -> str:
        """The board as text, White at the bottom."""
        lines = []
        for rank in range(7, -1, -1):
            lines.append(f"{rank + 1} " + " ".join(self.pieces.get(f + 8 * rank, ".") for f in range(8)))
        lines.append("  a b c d e f g h")
        return "\n".join(lines)
