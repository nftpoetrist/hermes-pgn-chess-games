"""Reading PGN files (Portable Game Notation): games, their tag pairs, moves, comments, NAGs and variations.

One pass over the text, without recursion. A game ends at its result, or where the next game's tags begin.
"""
from __future__ import annotations

import re
import time
from collections.abc import Iterator
from dataclasses import dataclass, field

MAX_DEPTH = 50  # of nested variations; deeper ones are skipped and reported
MAX_TAG_CHARS = 1_000  # of one tag value
MAX_ITEMS = 100_000  # moves, NAGs, comments and variations kept for one game; the rest is skipped and reported
MAX_PROBLEMS = 20  # reported for one game
RESULTS = ("1-0", "0-1", "1/2-1/2", "*")
NAG_SYMBOLS = {1: "!", 2: "?", 3: "!!", 4: "??", 5: "!?", 6: "?!"}
_SUFFIX_NAGS = {"!": 1, "?": 2, "!!": 3, "??": 4, "!?": 5, "?!": 6}

_TOKEN = re.compile(r"""
    (?P<comment>\{[^}]*\}?)
  | (?P<line_comment>;[^\n]*)
  | (?P<escape>(?:(?<=\n)|^)%[^\n]*)
  | (?P<tag>\[[^\]\n]*\]?)
  | (?P<open>\()
  | (?P<close>\))
  | (?P<nag>\$[0-9]{1,3})
  | (?P<result>1-0|0-1|1/2-1/2|\*)
  | (?P<number>[0-9]+\.+|[0-9]+(?=\s|$))
  | (?P<suffix>[!?]{1,2})
  | (?P<move>[A-Za-z0-9_+#=:/@-]+(?:[!?]{1,2})?)
  | (?P<space>\s+)
  | (?P<other>.)
""", re.X)
_TAG_PAIR = re.compile(r'\[\s*([A-Za-z0-9_]+)\s+"((?:[^"\\]|\\.)*)"\s*\]')


@dataclass
class Node:
    """A move, with what follows it in the movetext before the next move."""
    san: str
    nags: list[int] = field(default_factory=list)
    comments: list[str] = field(default_factory=list)
    variations: list[Line] = field(default_factory=list)  # alternatives to this move


@dataclass
class Line:
    comments: list[str] = field(default_factory=list)  # before its first move
    moves: list[Node] = field(default_factory=list)


@dataclass
class Game:
    number: int  # in its file, from 1
    line: int  # where it starts
    headers: dict[str, str] = field(default_factory=dict)
    main: Line = field(default_factory=Line)
    result: str = ""  # as it ends the movetext
    problems: list[str] = field(default_factory=list)
    items: int = 0  # kept: moves, NAGs, comments and variations

    def report(self, problem: str) -> None:
        if len(self.problems) < MAX_PROBLEMS:
            self.problems.append(problem)
        elif len(self.problems) == MAX_PROBLEMS:
            self.problems.append("more problems are not listed")

    def mainline(self) -> list[str]:
        return [node.san for node in self.main.moves]


def _unescape(value: str) -> str:
    return re.sub(r"\\(.)", r"\1", value)


def read(text: str, deadline: float | None = None) -> Iterator[Game]:
    """The games in *text*, in order; up to *deadline* (a time.monotonic() value), if one is given."""
    if text.startswith("\ufeff"):
        text = text[1:]
    number, line = 0, 1
    game: Game | None = None
    stack: list[Line] = []  # the lines being read: the main line, then open variations
    skipped = 0  # depth inside variations too deep to keep
    moved = False  # the game has movetext already

    def finish() -> Game | None:
        nonlocal game
        done = game
        if done is not None:
            if len(stack) > 1 or skipped:
                done.report("a variation is not closed")
            game = None
        return done

    def start() -> Game:
        nonlocal game, number, moved, skipped
        number += 1
        game = Game(number, line)
        stack[:] = [game.main]
        moved, skipped = False, 0
        return game

    position = 0
    for count, found in enumerate(_TOKEN.finditer(text)):
        if deadline is not None and count % 4096 == 0 and time.monotonic() > deadline:
            if game is not None:
                game.report(f"line {line}: reading stopped here: out of time")
                yield game
            return
        kind, value = found.lastgroup, found.group()
        line += text.count("\n", position, found.start())
        position = found.start()
        if kind in ("space", "escape", "line_comment"):
            continue
        if kind == "tag":
            if game is not None and moved:
                if done := finish():
                    yield done
            current = game or start()
            pair = _TAG_PAIR.fullmatch(value)
            if pair:
                current.headers[pair.group(1)] = _unescape(pair.group(2))[:MAX_TAG_CHARS]
            else:
                current.report(f"line {line}: not a tag pair: {value[:80]}")
            continue
        current = game or start()
        if kind == "result":
            if len(stack) == 1 and not skipped:
                current.result = value
                if done := finish():
                    yield done
            continue
        moved = True
        if skipped:  # inside a variation too deep to keep: only its brackets count
            skipped += {"open": 1, "close": -1}.get(kind, 0)
            continue
        here = stack[-1]
        if kind in ("move", "suffix", "nag", "comment", "open"):
            if current.items >= MAX_ITEMS:
                if current.items == MAX_ITEMS:
                    current.report(f"line {line}: the game is too long; the rest of it is skipped")
                    current.items += 1
                if kind == "open":
                    skipped = 1
                continue
            current.items += 1
        if kind == "move":
            text_move = value.rstrip("!?")
            node = Node(text_move)
            if suffix := value[len(text_move):]:
                node.nags.append(_SUFFIX_NAGS.get(suffix, 0) or 0)
            here.moves.append(node)
        elif kind == "suffix" and here.moves:
            here.moves[-1].nags.append(_SUFFIX_NAGS[value] if value in _SUFFIX_NAGS else 0)
        elif kind == "nag" and here.moves:
            here.moves[-1].nags.append(int(value[1:]))
        elif kind == "comment":
            if not value.endswith("}"):
                current.report(f"line {line}: a comment is not closed")
            comment = " ".join(value[1:].removesuffix("}").split())
            if comment:
                (here.moves[-1].comments if here.moves else here.comments).append(comment)
        elif kind == "open":
            if len(stack) > MAX_DEPTH:
                skipped = 1
                current.report(f"line {line}: variations nested more than {MAX_DEPTH} deep are skipped")
            elif here.moves:
                variation = Line()
                here.moves[-1].variations.append(variation)
                stack.append(variation)
            else:
                current.report(f"line {line}: a variation before any move")
                skipped = 1
        elif kind == "close":
            if len(stack) > 1:
                stack.pop()
            else:
                current.report(f"line {line}: a ) without (")
        elif kind == "other" or (kind in ("nag", "suffix") and not here.moves):
            current.report(f"line {line}: unexpected {value[:20]!r}")
    if done := finish():
        if done.headers or done.main.moves or done.main.comments:
            if not done.result:
                done.report("the game has no result at its end")
            yield done
