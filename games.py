"""What the tools answer: finding games, with each player's score, and showing one game and its positions."""
from __future__ import annotations

import json
import os
import re
import time as clock
import unicodedata
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from . import board, pgn
from .pgn import Game, Line

SUFFIXES = (".pgn",)
MAX_FILES = 500
WALK_BUDGET = 20_000
MAX_FILE_BYTES = 64 * 1024 * 1024
MAX_CALL_BYTES = 256 * 1024 * 1024  # of all files one call reads
MAX_SECONDS = 60  # for reading the files in one call
MAX_PLIES = 2_000  # of a main line that is played through
MAX_RESULT = 120_000  # characters of one answer
MAX_MATCHES = 50_000  # games kept for sorting and scores in one search
STANDARD = ("", "standard", "from position")


class SettingsError(ValueError):
    """The plugin settings are unusable."""


class LookupFailed(ValueError):
    """A file or game asked for does not exist."""


def configured_paths(value: Any) -> list[Path]:
    if value in (None, ""):
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list) or not all(isinstance(p, str) and p.strip() for p in value):
        raise SettingsError("settings.paths must be a list of .pgn files or folders holding them")
    return [Path(p.strip()).expanduser() for p in value]


def discover(paths: list[Path], problems: list[str]) -> dict[str, Path]:
    """The files under *paths* by the name the tools use: the file name, numbered when it repeats."""
    found: dict[str, Path] = {}
    seen: set[str] = set()
    for root in paths:
        if root.is_file():
            files: Iterator[Path] = iter([root])
        elif root.is_dir():
            files = _walk(root, problems)
        else:
            problems.append(f"{root}: no such file or folder")
            continue
        for path in files:
            real = os.path.realpath(path)
            if real in seen:
                continue
            seen.add(real)
            if len(found) >= MAX_FILES:
                problems.append(f"only the first {MAX_FILES} files are used")
                return found
            name, number = path.name, 2
            while name in found:
                name, number = f"{path.stem} ({number}){path.suffix}", number + 1
            found[name] = path
    return found


def _walk(root: Path, problems: list[str]) -> Iterator[Path]:
    looked = 0
    for folder, names, files in os.walk(root, onerror=lambda exc: problems.append(str(exc))):
        looked += 1
        if looked > WALK_BUDGET:
            problems.append(f"{root}: stopped looking after {WALK_BUDGET} folders")
            return
        names[:] = sorted(n for n in names if not n.startswith("."))
        for name in sorted(files):
            path = Path(folder, name)
            if name.lower().endswith(SUFFIXES) and not name.startswith(".") and not path.is_symlink():
                yield path


def decode(data: bytes) -> tuple[str, str]:
    """The text of a file and the encoding it was read in: UTF-8 if it is valid, else Latin-1, which older PGN
    files use (the PGN standard asks for it)."""
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return data.decode("latin-1"), "latin-1"


def fold(text: str) -> str:
    """For comparing: case and accents ignored, so that Nepo finds Nepomniachtchi and Tal finds Tál."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


class Library:
    """The configured files for one call."""

    def __init__(self, paths: list[Path], wanted: str | None):
        self.problems: list[str] = []
        self.files_read: list[dict[str, Any]] = []
        self.files = discover(paths, self.problems)
        if wanted is not None:
            if wanted not in self.files:
                raise LookupFailed(f"no configured file is named {wanted!r}; the files are: "
                                   + (", ".join(list(self.files)[:20]) or "none"))
            self.files = {wanted: self.files[wanted]}

    def games(self) -> Iterator[tuple[str, Game]]:
        left = MAX_CALL_BYTES
        end = clock.monotonic() + MAX_SECONDS
        for file, path in self.files.items():
            if clock.monotonic() > end:
                self.problems.append(f"{file} and the files after it were not read: more than {MAX_SECONDS} s")
                return
            try:
                size = path.stat().st_size
                if size > MAX_FILE_BYTES:
                    self.problems.append(f"{file}: larger than {MAX_FILE_BYTES // 2**20} MB, not read")
                    continue
                left -= size
                if left < 0:
                    self.problems.append(f"{file} and the files after it were not read: more than "
                                         f"{MAX_CALL_BYTES // 2**20} MB in all; pass file")
                    return
                with open(path, "rb") as handle:
                    data = handle.read(MAX_FILE_BYTES + 1)
            except OSError as exc:
                self.problems.append(f"{file}: {exc.strerror or exc}")
                continue
            text, encoding = decode(data)
            row: dict[str, Any] = {"file": file, "games": 0}
            if encoding != "utf-8":
                row["read_as"] = encoding
            self.files_read.append(row)
            for game in pgn.read(text, end):
                row["games"] += 1
                yield file, game
                if clock.monotonic() > end:
                    self.problems.append(f"{file}: stopped after game {game.number}: more than {MAX_SECONDS} s")
                    return
            if clock.monotonic() > end:
                self.problems.append(f"{file}: reading stopped: more than {MAX_SECONDS} s")
                return

    def finish(self, out: dict[str, Any]) -> dict[str, Any]:
        files = self.files_read
        if len(files) > 50:
            files = [{"files": len(files), "games": sum(f["games"] for f in files)}]
        out = {"files": files, **out}
        if self.problems:
            out["problems"] = self.problems[:50]
        for most in (100, 50, 20, 10, 5, 2):
            if len(json.dumps(out, ensure_ascii=False)) <= MAX_RESULT:
                break
            out = _shorten(out, most)
            out["shortened"] = f"too long: only the first {most} entries of each list, and long texts are cut"
        return out


def _shorten(value: Any, most: int) -> Any:
    if isinstance(value, dict):
        return {key: _shorten(item, most) for key, item in list(value.items())[:most]}
    if isinstance(value, list):
        return [_shorten(item, most) for item in value[:most]]
    return value[:most * 50] + "…" if isinstance(value, str) and len(value) > most * 50 else value


# --- Finding games ---------------------------------------------------------------------------------------

def bare(san: str) -> str:
    """A move without check signs and annotations, and castling with letters: Nf3+ is Nf3, 0-0 is O-O."""
    return san.rstrip("+#!?").replace("0", "O") if san[:1] in "0O" else san.rstrip("+#!?")


def year(game: Game) -> int | None:
    found = re.match(r"([0-9]{4})", game.headers.get("Date", ""))
    return int(found.group(1)) if found else None


def eco_range(text: str) -> tuple[str, str]:
    """B90, B9 (B90 to B99), B or a range such as B20-B99."""
    text = text.strip().upper()
    first, dash, last = text.partition("-")
    ok = re.compile(r"[A-E](?:[0-9][0-9]?)?")
    if not ok.fullmatch(first.strip()) or (dash and not ok.fullmatch(last.strip())):
        raise ValueError("eco must be a code such as B90, a start such as B9, or a range such as B20-B99")
    first, last = first.strip(), (last.strip() if dash else first.strip())
    return first.ljust(3, "0"), last.ljust(3, "9")


def _names(game: Game, side: str) -> str:
    return fold(game.headers.get(side, ""))


def matcher(wanted: dict[str, Any]):
    """A test for one game from the filters given."""
    tests = []
    for key, sides in (("player", ("White", "Black")), ("white", ("White",)), ("black", ("Black",))):
        if words := fold(wanted.get(key, "")).replace(",", " ").split():
            tests.append(lambda game, words=words, sides=sides: any(
                all(word in _names(game, side) for word in words) for side in sides))
    for key, header in (("event", "Event"), ("site", "Site"), ("opening", "Opening")):
        if words := fold(wanted.get(key, "")).split():
            tests.append(lambda game, words=words, header=header: all(
                word in fold(game.headers.get(header, "") + " " + game.headers.get("Variation", "")
                             if header == "Opening" else game.headers.get(header, "")) for word in words))
    if "result" in wanted:
        tests.append(lambda game: game.headers.get("Result", game.result) == wanted["result"])
    if "eco" in wanted:
        low, high = eco_range(wanted["eco"])
        tests.append(lambda game: low <= game.headers.get("ECO", "").strip().upper()[:3] <= high
                     and bool(game.headers.get("ECO", "").strip()))
    if "year_from" in wanted or "year_to" in wanted:
        low, high = wanted.get("year_from", 0), wanted.get("year_to", 9999)
        tests.append(lambda game: (y := year(game)) is not None and low <= y <= high)
    if moves := [bare(m) for m in re.sub(r"[0-9]+\.+", " ", wanted.get("moves", "")).split()]:
        tests.append(lambda game: [bare(m) for m in game.mainline()[:len(moves)]] == moves)
    return lambda game: all(test(game) for test in tests)


def _summary(file: str, game: Game) -> dict[str, Any]:
    out: dict[str, Any] = {"file": file, "game": game.number}
    for header in ("White", "Black", "WhiteElo", "BlackElo", "Result", "Date", "Event", "Round", "ECO", "Opening"):
        value = game.headers.get(header, "")
        if value and value not in ("?", "????.??.??", "-"):
            out[header.lower().replace("elo", "_elo")] = value
    if "result" not in out and game.result:
        out["result"] = game.result
    out["moves"] = (len(game.main.moves) + 1) // 2
    if game.headers.get("Variant", "").strip().lower() not in STANDARD:
        out["variant"] = game.headers["Variant"]
    return out


def search(library: Library, wanted: dict[str, Any], limit: int, offset: int) -> dict[str, Any]:
    matches = matcher(wanted)
    found, total = [], 0
    for file, game in library.games():
        if matches(game):
            total += 1
            if total <= MAX_MATCHES:
                found.append(_summary(file, game))
    if total > MAX_MATCHES:
        library.problems.append(f"{total} games match; only the first {MAX_MATCHES} found are sorted and counted in "
                                "the score and openings: narrow the search")
    # Newest first; games without a date last; otherwise in the order of the files.
    found.sort(key=lambda row: re.sub(r"[^0-9]", "0", row.get("date", "0")), reverse=True)
    out: dict[str, Any] = {"total": total, "games": found[offset:offset + limit]}
    if len(found) > offset + limit:
        out["next_offset"] = offset + limit
    for key in ("player", "white", "black"):
        if key in wanted:
            out["score"] = _score(found, wanted[key], key)
            break
    openings = Counter(" ".join(x for x in (row.get("eco", ""), row.get("opening", "")) if x) for row in found)
    openings.pop("", None)
    if openings and len(found) > 1:
        out["openings"] = dict(openings.most_common(10))
    return library.finish(out)


def _score(rows: list[dict[str, Any]], who: str, key: str) -> dict[str, Any]:
    """Wins, draws and losses of the player asked for, with White and with Black."""
    words = fold(who).replace(",", " ").split()
    out: dict[str, Any] = {}
    for side, win in (("white", "1-0"), ("black", "0-1")):
        if key not in ("player", side):
            continue
        games = [row for row in rows if all(word in fold(row.get(side, "")) for word in words)]
        tally = Counter("win" if row.get("result") == win else "draw" if row.get("result") == "1/2-1/2"
                        else "unfinished" if row.get("result") in ("*", None) else "loss" for row in games)
        if games:
            out[f"with_{side}"] = {"games": len(games), **{k: tally[k] for k in ("win", "draw", "loss", "unfinished")
                                                            if tally[k]}}
    decided = [v for v in out.values()]
    points = sum(v.get("win", 0) + v.get("draw", 0) / 2 for v in decided)
    played = sum(v["games"] - v.get("unfinished", 0) for v in decided)
    if played:
        out["points"] = f"{points:g} of {played} ({100 * points / played:.0f}%)"
    return out


# --- One game ----------------------------------------------------------------------------------------------

def movetext(line: Line, white: bool, number: int, comments: bool, variations: bool) -> str:
    """The moves as PGN text, with move numbers, NAGs, and optionally comments and variations. Variations are
    written without recursion: each one is a frame on a stack, opened with ( and closed with )."""
    parts: list[str] = []

    def say_comments(texts: list[str]) -> bool:
        if comments and texts:
            parts.append("{" + " ".join(texts) + "}")
            return True
        return False

    # A frame: line, next move, white to move, move number, number needed (after a comment or variation),
    # and whether it is a variation that is still to be opened.
    stack: list[list[Any]] = [[line, 0, white, number, True, False]]
    say_comments(line.comments)
    while stack:
        frame = stack[-1]
        current, index, to_move, move_no, fresh, closed = frame
        if closed:  # a variation starting
            parts.append("(")
            say_comments(current.comments)
            frame[5] = False
        if index >= len(current.moves):
            stack.pop()
            if stack:  # the end of a variation; the line it left goes on with a move number
                parts.append(")")
                stack[-1][4] = True
            continue
        node = current.moves[index]
        if to_move:
            parts.append(f"{move_no}.")
        elif fresh:
            parts.append(f"{move_no}...")
        parts.append(node.san + "".join(pgn.NAG_SYMBOLS.get(n, f" ${n}") for n in node.nags))
        frame[1:5] = [index + 1, not to_move, move_no + (0 if to_move else 1), say_comments(node.comments)]
        if variations and node.variations:
            # Alternatives to this move: played by the same side, with the same number; the first one first.
            stack.extend([v, 0, to_move, move_no, True, True] for v in reversed(node.variations))
    text = ""
    for part in parts:  # a space between tokens, but not inside the brackets of a variation
        text += ("" if not text or text.endswith("(") or part == ")" else " ") + part
    return text


def replay(game: Game) -> dict[str, Any]:
    """The positions of the main line: the start, and the one after each move, as far as the moves are legal."""
    variant = game.headers.get("Variant", "").strip()
    if variant.lower() not in STANDARD:
        return {"positions": [], "error": f"positions are not worked out for {variant} games"}
    try:
        position = board.Position.from_fen(game.headers.get("FEN") or board.START)
    except board.BadPosition as exc:
        return {"positions": [], "error": f"the FEN tag cannot be used: {exc}"}
    positions, played = [position], []
    for node in game.main.moves[:MAX_PLIES]:
        try:
            if node.san in ("--", "Z0"):  # a null move: the other side moves
                move, after = None, position.copy()
                after.white, after.ep, after.halfmove = not position.white, None, position.halfmove + 1
                after.fullmove += 0 if position.white else 1
            else:
                move = position.parse_san(node.san)
                after = position.play(move)
        except board.IllegalMove as exc:
            number = position.fullmove
            return {"positions": positions, "played": played,
                    "error": f"move {number}{'.' if position.white else '...'} {exc}; positions stop there"}
        played.append("--" if move is None else position.san(move))
        positions.append(after)
        position = after
    out: dict[str, Any] = {"positions": positions, "played": played}
    if len(game.main.moves) > MAX_PLIES:
        out["error"] = f"only the first {MAX_PLIES} moves are played through"
    return out


def _describe(position: board.Position, last: str | None) -> dict[str, Any]:
    out: dict[str, Any] = {"fen": position.fen(), "board": position.picture(),
                           "to_move": "white" if position.white else "black"}
    if last:
        out["last_move"] = last
    if position.in_check():
        out["check"] = True
    if not position.legal_moves():
        out["end"] = "checkmate" if position.in_check() else "stalemate"
    return out


def show(library: Library, file: str, number: int, comments: bool, variations: bool, after: tuple[int, str] | None
         ) -> dict[str, Any]:
    game = next((g for f, g in library.games() if g.number == number), None) if file in library.files else None
    if game is None:
        total = library.files_read[-1]["games"] if library.files_read else 0
        raise LookupFailed(f"{file} has no game {number}; it has {total}")
    played = replay(game)
    positions = played["positions"]
    if positions:
        start_white, start_number = positions[0].white, positions[0].fullmove
    else:  # no position could be set up: the move numbers come from the FEN as far as it can be read
        fields = (game.headers.get("FEN") or "").split()
        start_white = fields[1:2] != ["b"]
        start_number = int(fields[5]) if len(fields) > 5 and fields[5].isdigit() and int(fields[5]) else 1
    out: dict[str, Any] = {"file": file, "game": number, "headers": game.headers,
                           "moves": movetext(game.main, start_white, start_number, comments, variations)}
    if game.result:
        out["moves"] = (out["moves"] + " " + game.result).strip()
    out["plies"] = len(game.main.moves)
    if played.get("error"):
        out["positions_note"] = played["error"]
    if after is not None:
        move_number, side = after
        found = next((i for i in range(1, len(positions)) if positions[i - 1].fullmove == move_number
                      and positions[i - 1].white == (side == "white")), None)
        if found is None:
            raise LookupFailed(f"game {number} has no position after move {move_number} for {side}"
                               + (f" ({played['error']})" if played.get("error") else ""))
        out["position"] = _describe(positions[found], played["played"][found - 1])
    if positions:
        out["final_position"] = _describe(positions[-1], played["played"][-1] if played["played"] else None)
    if game.problems:
        out["problems"] = game.problems[:20]
    return library.finish(out)
