"""Tests on PGN files written here, by the PGN standard and the rules of chess.

Set ``PGN_CHESS_GAMES_REAL`` to .pgn files or folders (separated by the OS path separator) to also read real
files and compare every game, tag, move and position with the ``chess`` package (python-chess).
"""
import importlib
import json
import os
import socket
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

IMMORTAL = """\
[Event "Casual Game"]
[Site "London ENG"]
[Date "1851.06.21"]
[Round "?"]
[White "Anderssen, Adolf"]
[Black "Kieseritzky, Lionel"]
[Result "1-0"]
[ECO "C33"]
[Opening "King's Gambit Accepted"]
[Variation "Bishop's Gambit"]

1. e4 e5 2. f4 exf4 3. Bc4 Qh4+ 4. Kf1 b5 5. Bxb5 Nf6 6. Nf3 Qh6 7. d3 Nh5 8. Nh4 Qg5
9. Nf5 c6 10. g4 Nf6 11. Rg1 cxb5 12. h4 Qg6 13. h5 Qg5 14. Qf3 Ng8 15. Bxf4 Qf6
16. Nc3 Bc5 17. Nd5 Qxb2 18. Bd6 Bxg1 19. e5 Qxa1+ 20. Ke2 Na6 21. Nxg7+ Kd8
22. Qf6+ Nxf6 23. Be7# 1-0
"""

OPERA = """\
[Event "Paris Opera"]
[Site "Paris FRA"]
[Date "1858.11.02"]
[White "Morphy, Paul"]
[Black "Duke Karl / Count Isouard"]
[Result "1-0"]
[ECO "C41"]
[Opening "Philidor Defense"]

{The Opera Game.} 1. e4 e5 2. Nf3 d6 3. d4 Bg4 $6 {Black pins the knight.} (3... exd4 4. Nxd4 (4. Qxd4)) 4. dxe5
Bxf3 5. Qxf3 dxe5 6. Bc4 Nf6 7. Qb3 Qe7 8. Nc3 c6 9. Bg5 b5? 10. Nxb5! cxb5 11. Bxb5+ Nbd7 12. O-O-O Rd8
13. Rxd7 Rxd7 14. Rd1 Qe6 15. Bxd7+ Nxd7 16. Qb8+ $1 Nxb8 17. Rd8# 1-0
"""

MORE = """\
[Event "Club Championship"]
[Site "Budapest HUN"]
[Date "1960.??.??"]
[White "T\u00e1l, Mih\u00e1il"]
[Black "Morphy, Paul"]
[Result "1/2-1/2"]
[ECO "B90"]
[Opening "Sicilian Defense"]
[Variation "Najdorf Variation"]

1. e4 c5 2. Nf3 d6 3. d4 cxd4 4. Nxd4 Nf6 5. Nc3 a6 1/2-1/2

[Event "Club Championship"]
[Date "1961.03.04"]
[White "Morphy, Paul"]
[Black "Anderssen, Adolf"]
[Result "0-1"]
[ECO "B20"]

1. e4 c5 0-1

[Event "Endgame study"]
[White "Study"]
[Black "?"]
[Result "*"]
[SetUp "1"]
[FEN "4k3/8/8/8/3p4/8/4P3/4K3 b - - 0 40"]

40... Kd7 41. e4 dxe3 42. Kf1 e2+ 43. Kf2 e1=N *
"""


@pytest.fixture(scope="module")
def plugin():
    sys.path.insert(0, str(ROOT.parent))
    try:
        return importlib.import_module(ROOT.name)
    finally:
        sys.path.remove(str(ROOT.parent))


@pytest.fixture(scope="module")
def pgn(plugin):
    return sys.modules[f"{ROOT.name}.pgn"]


@pytest.fixture(scope="module")
def board(plugin):
    return sys.modules[f"{ROOT.name}.board"]


@pytest.fixture(scope="module")
def games_module(plugin):
    return sys.modules[f"{ROOT.name}.games"]


class _Ctx:
    """The slice of Hermes's PluginContext this plugin uses."""

    def __init__(self, settings):
        self.settings, self.tools = settings, {}

    def get_config(self, key, default=None):
        return self.settings.get(key, default)

    def register_tool(self, **kw):
        self.tools[kw["name"]] = kw


def _tools(plugin, *paths):
    ctx = _Ctx({"paths": [str(p) for p in paths]})
    plugin.register(ctx)
    return {name: (lambda handler: lambda **args: json.loads(handler(args)))(kw["handler"])
            for name, kw in ctx.tools.items()}


def _write(path: Path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text if isinstance(text, bytes) else text.encode())
    return path


@pytest.fixture
def folder(tmp_path):
    folder = tmp_path / "chess"
    _write(folder / "classics.pgn", IMMORTAL + "\n" + OPERA)
    _write(folder / "club/more.pgn", MORE)
    _write(folder / "notes.txt", IMMORTAL)
    return folder


@pytest.fixture
def tools(plugin, folder):
    return _tools(plugin, folder)


def test_registers_the_declared_tools_only_while_configured(plugin):
    ctx = _Ctx({})
    plugin.register(ctx)
    declared = (ROOT / "plugin.yaml").read_text(encoding="utf-8")
    assert list(ctx.tools) == ["pgn_search", "pgn_game"]
    assert all(f"  - {name}\n" in declared for name in ctx.tools)
    assert not any(kw["check_fn"]() for kw in ctx.tools.values())
    ctx.settings["paths"] = "~/chess"
    assert all(kw["check_fn"]() for kw in ctx.tools.values())
    ctx.settings["paths"] = [3]
    assert not any(kw["check_fn"]() for kw in ctx.tools.values())
    assert "settings.paths" in json.loads(ctx.tools["pgn_search"]["handler"]({}))["error"]
    ctx.settings["paths"] = []
    assert "no paths" in json.loads(ctx.tools["pgn_game"]["handler"]({"file": "a.pgn", "game": 1}))["error"]


# --- Reading PGN --------------------------------------------------------------------------------------------

def _tree(line):
    """A line as nested lists: each move with its NAGs, comments and variations."""
    out = []
    for node in line.moves:
        item = [node.san]
        if node.nags:
            item.append(node.nags)
        if node.comments:
            item.append(node.comments)
        item.extend(_tree(v) for v in node.variations)
        out.append(item[0] if len(item) == 1 else item)
    return out


def test_tags_moves_comments_nags_and_variations(pgn):
    games = list(pgn.read(IMMORTAL + OPERA))
    assert [g.number for g in games] == [1, 2] and [g.line for g in games] == [1, 16]
    immortal, opera = games
    assert immortal.headers["White"] == "Anderssen, Adolf" and immortal.headers["Round"] == "?"
    assert len(immortal.mainline()) == 45 and immortal.mainline()[-1] == "Be7#" and immortal.result == "1-0"
    assert opera.main.comments == ["The Opera Game."]
    assert _tree(opera.main)[:6] == [
        "e4", "e5", "Nf3", "d6", "d4",
        ["Bg4", [6], ["Black pins the knight."], ["exd4", ["Nxd4", ["Qxd4"]]]]]
    assert _tree(opera.main)[16:20] == ["Bg5", ["b5", [2]], ["Nxb5", [1]], "cxb5"]
    assert _tree(opera.main)[30] == ["Qb8+", [1]]
    assert not immortal.problems and not opera.problems


def test_tag_values_escapes_and_bad_tags(pgn):
    game = next(pgn.read('[White "The \\"Magician\\" \\\\ Riga"]\n[Bad tag]\n[Long "' + "x" * 2000 + '"]\n1. e4 *'))
    assert game.headers["White"] == 'The "Magician" \\ Riga'
    assert len(game.headers["Long"]) == pgn.MAX_TAG_CHARS
    assert game.problems == ["line 2: not a tag pair: [Bad tag]"]


def test_line_comments_escape_lines_and_bom(pgn):
    text = "\ufeff% a line for some program\n[Event \"E\"]\n1. e4 ; a comment to the end of the line 2. d4\ne5 %\n*"
    game = next(pgn.read(text))
    assert game.headers == {"Event": "E"} and game.mainline() == ["e4", "e5"]
    assert game.problems == ["line 4: unexpected '%'"]


def test_games_end_at_their_result_or_at_the_next_tags(pgn):
    text = "1. e4 e5 1-0 1. d4 d5 *\n[White \"A\"]\n1. c4\n\n[White \"B\"]\n1. Nf3 0-1\n[White \"C\"]"
    games = list(pgn.read(text))
    assert [(g.headers.get("White"), g.mainline(), g.result) for g in games] == [
        (None, ["e4", "e5"], "1-0"), (None, ["d4", "d5"], "*"), ("A", ["c4"], ""), ("B", ["Nf3"], "0-1"),
        ("C", [], "")]
    assert games[2].problems == [] and games[4].problems == ["the game has no result at its end"]


def test_results_inside_variations_and_move_suffixes(pgn):
    game = next(pgn.read("1. e4 (1. d4 1-0) e5!? 2. Nf3 !! $14 2... Nc6?? *"))
    assert _tree(game.main) == [["e4", ["d4"]], ["e5", [5]], ["Nf3", [3, 14]], ["Nc6", [4]]]
    assert game.result == "*"


@pytest.mark.parametrize("text, problem", [
    ("1. e4 {never closed", "line 1: a comment is not closed"),
    ("1. e4 (1. d4 *", "a variation is not closed"),
    ("1. e4 ) e5 *", "line 1: a ) without ("),
    ("(1. d4) 1. e4 *", "line 1: a variation before any move"),
    ("$3 1. e4 *", "line 1: unexpected '$3'"),
    ("1. e4 & *", "line 1: unexpected '&'"),
    ("1. e4", "the game has no result at its end"),
])
def test_problems(pgn, text, problem):
    assert problem in next(pgn.read(text)).problems


def test_deep_variations_are_skipped_and_long_games_cut(pgn, monkeypatch):
    monkeypatch.setattr(pgn, "MAX_DEPTH", 2)
    game = next(pgn.read("1. e4 (1. d4 (1. c4 (1. Nf3 (1. g3) 1... d5) 1... e5) 1... Nf6) 1... c5 *"))
    assert _tree(game.main) == [["e4", [["d4", ["c4", "e5"]], "Nf6"]], "c5"]
    assert game.problems == ["line 1: variations nested more than 2 deep are skipped"] and game.result == "*"
    game = next(pgn.read('[Event "E"]\n(1. d4 (1. c4) e5'))  # a skipped variation that is never closed
    assert game.problems == ["line 2: a variation before any move", "a variation is not closed",
                             "the game has no result at its end"]
    monkeypatch.setattr(pgn, "MAX_ITEMS", 5)
    game = next(pgn.read("1. e4 {a} e5 $1 2. Nf3 Nc6 (2... d6) 3. Bb5 *"))
    assert _tree(game.main) == [["e4", ["a"]], ["e5", [1]], "Nf3"]
    assert game.problems == ["line 1: the game is too long; the rest of it is skipped"] and game.result == "*"


def test_problems_are_capped(pgn):
    game = next(pgn.read("&" * 1000 + " *"))
    assert len(game.problems) == pgn.MAX_PROBLEMS + 1 and game.problems[-1] == "more problems are not listed"


def test_reading_stops_at_the_deadline(pgn):
    assert list(pgn.read(IMMORTAL, deadline=time.monotonic() + 60))[0].result == "1-0"
    stopped = list(pgn.read("1. e4 e5 " * 10000, deadline=time.monotonic() - 1))
    assert stopped == []
    times = [0.0]

    class Clock:  # in time for the first look, out of time for the next
        @staticmethod
        def monotonic():
            return times.pop() if times else float("inf")
    original = pgn.time
    pgn.time = Clock
    try:
        games = list(pgn.read("1. e4 " * 5000, deadline=100.0))
    finally:
        pgn.time = original
    assert len(games) == 1 and games[0].problems[-1].endswith("reading stopped here: out of time")


# --- The rules of chess -------------------------------------------------------------------------------------

@pytest.mark.parametrize("fen", [
    "", "8/8/8/8/8/8/8/8 w - - 0 1", "4k3/8/8/8/8/8/8/4K2K w - - 0 1", "4k3/8/8/8/8/8/8 w - - 0 1",
    "4k3/9/8/8/8/8/8/4K3 w - - 0 1", "4k3/8/8/8/8/8/8/4K3 x - - 0 1", "4k3/8/8/8/8/8/8/4K3 w X - 0 1",
    "4k3/8/8/8/8/8/8/4K3 w - e4 0 1", "4k3/8/8/8/8/8/8/4K3 w - - a 1", "4k3/8/8/8/8/8/8/4KX2 w - - 0 1",
    "4k3/8/8/8/8/8/8/4K3 w - - 0 1 5",
])
def test_bad_fens(board, fen):
    with pytest.raises(board.BadPosition):
        board.Position.from_fen(fen)


def test_fen_castling_and_en_passant_fields_are_cleaned(board):
    assert board.Position.from_fen("r3k3/8/8/8/8/8/8/4K2R w KQkq - 0 1").fen() == "r3k3/8/8/8/8/8/8/4K2R w Kq - 0 1"
    # e3 is no en passant square: no pawn on e4 behind it.
    assert board.Position.from_fen("4k3/8/8/8/3p4/8/8/4K3 b - e3 0 1").ep is None
    # A real one, written only while a pawn can take there.
    assert board.Position.from_fen("4k3/8/8/8/3pP3/8/8/4K3 b - e3 0 1").fen() == "4k3/8/8/8/3pP3/8/8/4K3 b - e3 0 1"
    assert board.Position.from_fen("4k3/8/8/8/4P3/8/8/4K3 b - e3 0 1").fen() == "4k3/8/8/8/4P3/8/8/4K3 b - - 0 1"
    assert board.Position.from_fen("4k3/8/8/8/8/8/8/4K3 w - -").fen() == "4k3/8/8/8/8/8/8/4K3 w - - 0 1"


def _play(board, fen, *moves):
    position = board.Position.from_fen(fen)
    sans = []
    for move in moves:
        parsed = position.parse_san(move)
        sans.append(position.san(parsed))
        position = position.play(parsed)
    return sans, position.fen()


def test_castling(board):
    fen = "r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1"
    assert _play(board, fen, "O-O", "0-0-0") == (["O-O", "O-O-O"], "2kr3r/8/8/8/8/8/8/R4RK1 w - - 2 2")
    assert _play(board, fen, "e1c1", "Kg8") == (["O-O-O", "O-O"], "r4rk1/8/8/8/8/8/8/2KR3R w - - 2 2")
    assert _play(board, fen, "Rh2", "Rxa1+")[1] == "4k2r/8/8/8/8/8/7R/r3K3 w k - 0 2"
    with pytest.raises(board.IllegalMove, match="castling is not legal"):  # f1 is attacked
        board.Position.from_fen("4kr2/8/8/8/8/8/8/4K2R w K - 0 1").parse_san("O-O")
    with pytest.raises(board.IllegalMove):  # out of check by castling
        board.Position.from_fen("4r1k1/8/8/8/8/8/8/4K2R w K - 0 1").parse_san("O-O")
    with pytest.raises(board.IllegalMove):  # a piece between
        board.Position.from_fen("4k3/8/8/8/8/8/8/RN2K3 w Q - 0 1").parse_san("O-O-O")
    assert _play(board, "4k3/8/8/8/8/8/8/R3K3 w Q - 0 1", "O-O-O")[0] == ["O-O-O"]  # b1 may be attacked
    assert _play(board, "1r2k3/8/8/8/8/8/8/R3K3 w Q - 0 1", "O-O-O")[0] == ["O-O-O"]


def test_pawns_en_passant_and_promotion(board):
    sans, fen = _play(board, "4k3/8/8/8/3p4/8/4P3/4K3 w - - 0 1", "e4", "dxe3", "Kd1", "e2+", "Kd2", "e1=N")
    assert sans == ["e4", "dxe3", "Kd1", "e2+", "Kd2", "e1=N"] and fen == "4k3/8/8/8/8/8/3K4/4n3 w - - 0 4"
    assert _play(board, "4k3/1P6/8/8/8/8/8/4K3 w - - 0 1", "b8Q+")[0] == ["b8=Q+"]
    assert _play(board, "2r1k3/1P6/8/8/8/8/8/4K3 w - - 0 1", "bxc8=r+")[0] == ["bxc8=R+"]
    with pytest.raises(board.IllegalMove):
        board.Position.from_fen("4k3/1P6/8/8/8/8/8/4K3 w - - 0 1").parse_san("b8")  # a promotion needs a piece
    with pytest.raises(board.IllegalMove):  # two squares only from the pawn's first square
        _play(board, "4k3/8/8/8/8/4P3/8/4K3 w - - 0 1", "e5")
    with pytest.raises(board.IllegalMove):  # the en passant chance is gone after one move
        _play(board, "4k3/8/8/8/3p4/8/4P3/4K3 w - - 0 1", "e4", "Ke7", "Kd2", "dxe3")
    sans, fen = _play(board, START_FEN, "e4", "e5")
    assert fen == "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2"  # no en passant square written


START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"


def test_disambiguation_pins_and_checks(board):
    rooks = "4k3/8/8/8/8/8/4K3/R6R w - - 0 1"
    assert _play(board, rooks, "Rad1")[0] == ["Rad1"]
    with pytest.raises(board.IllegalMove, match="ambiguous"):
        board.Position.from_fen(rooks).parse_san("Rd1")
    assert _play(board, "4k3/8/8/R7/8/8/8/R3K3 w - - 0 1", "R1a3")[0] == ["R1a3"]
    assert _play(board, "4k3/8/8/8/8/8/Q1Q5/Q3K3 w - - 0 1", "Qa2b1")[0] == ["Qa2b1"]
    # The knight on c3 is pinned, so Nd5 means the other one and needs no hint.
    assert _play(board, "4k3/8/8/4b3/8/2N3N1/8/K7 w - - 0 1", "Nge4")[0] == ["Ne4"]
    with pytest.raises(board.IllegalMove, match="not legal"):
        board.Position.from_fen("4k3/8/8/4b3/8/2N5/8/K7 w - - 0 1").parse_san("Nd5")
    assert _play(board, START_FEN, "f3", "e5", "g4", "Qh4#")[0] == ["f3", "e5", "g4", "Qh4#"]
    assert _play(board, START_FEN, "g1f3", "b8c6")[0] == ["Nf3", "Nc6"]  # long algebraic
    with pytest.raises(board.IllegalMove, match="not a move"):
        board.Position.from_fen(START_FEN).parse_san("Zz9")
    with pytest.raises(board.IllegalMove, match="no piece on e3"):
        board.Position.from_fen(START_FEN).parse_san("e3e4")


def test_halfmove_clock_and_null_moves(plugin, games_module, pgn):
    game = next(pgn.read("1. Nf3 Nf6 2. Ng1 -- 3. Nf3 Z0 4. e4 *"))
    played = games_module.replay(game)
    assert played["played"] == ["Nf3", "Nf6", "Ng1", "--", "Nf3", "--", "e4"]
    assert [p.fen().split()[4:] for p in played["positions"]] == [
        ["0", "1"], ["1", "1"], ["2", "2"], ["3", "2"], ["4", "3"], ["5", "3"], ["6", "4"], ["0", "4"]]


def test_checkmate_and_stalemate(plugin, games_module, board):
    mate = board.Position.from_fen("7k/6Q1/6K1/8/8/8/8/8 b - - 0 1")
    stalemate = board.Position.from_fen("7k/8/6QK/8/8/8/8/8 b - - 0 1")
    assert games_module._describe(mate, None)["end"] == "checkmate"
    assert games_module._describe(stalemate, None)["end"] == "stalemate" and "check" not in games_module._describe(
        stalemate, None)


# --- pgn_search ---------------------------------------------------------------------------------------------

def _found(out):
    return [(g["file"], g["game"]) for g in out["games"]]


def test_search_lists_newest_first(tools):
    out = tools["pgn_search"]()
    assert [f["file"] for f in out["files"]] == ["classics.pgn", "more.pgn"]
    assert out["total"] == 5
    assert _found(out) == [("more.pgn", 2), ("more.pgn", 1), ("classics.pgn", 2), ("classics.pgn", 1),
                           ("more.pgn", 3)]
    assert out["games"][3] == {
        "file": "classics.pgn", "game": 1, "white": "Anderssen, Adolf", "black": "Kieseritzky, Lionel",
        "result": "1-0", "date": "1851.06.21", "event": "Casual Game", "eco": "C33",
        "opening": "King's Gambit Accepted", "moves": 23}
    assert out["games"][4]["moves"] == 4 and out["games"][4]["result"] == "*"
    assert out["openings"] == {"B20": 1, "B90 Sicilian Defense": 1, "C33 King's Gambit Accepted": 1,
                               "C41 Philidor Defense": 1}


@pytest.mark.parametrize("args, found", [
    ({"player": "morphy"}, [("more.pgn", 2), ("more.pgn", 1), ("classics.pgn", 2)]),
    ({"player": "Paul Morphy"}, [("more.pgn", 2), ("more.pgn", 1), ("classics.pgn", 2)]),
    ({"player": "paul anderssen"}, []),
    ({"white": "morphy"}, [("more.pgn", 2), ("classics.pgn", 2)]),
    ({"black": "morphy"}, [("more.pgn", 1)]),
    ({"player": "tal"}, [("more.pgn", 1)]),
    ({"player": "T\u00c1L MIHAIL"}, [("more.pgn", 1)]),
    ({"event": "club"}, [("more.pgn", 2), ("more.pgn", 1)]),
    ({"site": "paris"}, [("classics.pgn", 2)]),
    ({"opening": "sicilian najdorf"}, [("more.pgn", 1)]),
    ({"opening": "bishop's gambit"}, [("classics.pgn", 1)]),
    ({"eco": "B"}, [("more.pgn", 2), ("more.pgn", 1)]),
    ({"eco": "b9"}, [("more.pgn", 1)]),
    ({"eco": "C33-C41"}, [("classics.pgn", 2), ("classics.pgn", 1)]),
    ({"result": "1/2-1/2"}, [("more.pgn", 1)]),
    ({"result": "*"}, [("more.pgn", 3)]),
    ({"year_from": 1859}, [("more.pgn", 2), ("more.pgn", 1)]),
    ({"year_from": 1850, "year_to": 1858}, [("classics.pgn", 2), ("classics.pgn", 1)]),
    ({"moves": "1. e4 c5"}, [("more.pgn", 2), ("more.pgn", 1)]),
    ({"moves": "e4 e5 f4"}, [("classics.pgn", 1)]),
    ({"moves": "1.e4 e5 2.Nf3 d6 3.d4 Bg4 4.dxe5 Bxf3 5.Qxf3 dxe5 6.Bc4 Nf6 7.Qb3 Qe7 8.Nc3 c6 9.Bg5 b5 "
               "10.Nxb5 cxb5 11.Bxb5 Nbd7 12.0-0-0"}, [("classics.pgn", 2)]),
    ({"player": "morphy", "result": "0-1"}, [("more.pgn", 2)]),
    ({"file": "more.pgn", "result": "1-0"}, []),
    ({"player": "nobody"}, []),
])
def test_search_filters(tools, args, found):
    assert _found(tools["pgn_search"](**args)) == found


def test_player_scores(tools):
    assert tools["pgn_search"](player="morphy")["score"] == {
        "with_white": {"games": 2, "win": 1, "loss": 1}, "with_black": {"games": 1, "draw": 1},
        "points": "1.5 of 3 (50%)"}
    assert tools["pgn_search"](white="anderssen")["score"] == {"with_white": {"games": 1, "win": 1},
                                                               "points": "1 of 1 (100%)"}
    assert tools["pgn_search"](black="study")["score"] == {}
    assert tools["pgn_search"](player="study")["score"] == {"with_white": {"games": 1, "unfinished": 1}}


def test_search_pages(tools):
    first = tools["pgn_search"](limit=2)
    assert len(first["games"]) == 2 and first["next_offset"] == 2
    last = tools["pgn_search"](limit=1, offset=4)
    assert _found(last) == [("more.pgn", 3)] and "next_offset" not in last


@pytest.mark.parametrize("tool, args, message", [
    ("pgn_search", {"player": 3}, "player must be text"),
    ("pgn_search", {"player": "x" * 201}, "at most 200"),
    ("pgn_search", {"result": "2-0"}, "result must be one of"),
    ("pgn_search", {"eco": "Z1"}, "eco must be a code"),
    ("pgn_search", {"eco": "B20-"}, "eco must be a code"),
    ("pgn_search", {"limit": 0}, "limit must be an integer from 1 to 100"),
    ("pgn_search", {"limit": True}, "limit must be an integer"),
    ("pgn_search", {"year_from": "1900"}, "year_from must be an integer"),
    ("pgn_search", {"file": "missing.pgn"}, "no configured file is named 'missing.pgn'"),
    ("pgn_game", {"game": 1}, "file is required"),
    ("pgn_game", {"file": "more.pgn"}, "game is required"),
    ("pgn_game", {"file": "more.pgn", "game": 0}, "game must be an integer from 1"),
    ("pgn_game", {"file": "more.pgn", "game": 9}, "more.pgn has no game 9; it has 3"),
    ("pgn_game", {"file": "more.pgn", "game": 1, "side": "red"}, "side must be white or black"),
    ("pgn_game", {"file": "more.pgn", "game": 1, "comments": "no"}, "comments must be true or false"),
    ("pgn_game", {"file": "more.pgn", "game": 1, "after_move": 6}, "game 1 has no position after move 6 for white"),
    ("pgn_game", {"file": "more.pgn", "game": 3, "after_move": 40}, "game 3 has no position after move 40 for white"),
])
def test_bad_arguments(tools, tool, args, message):
    assert message in tools[tool](**args)["error"]


# --- pgn_game -----------------------------------------------------------------------------------------------

def test_game_moves_and_final_position(tools):
    out = tools["pgn_game"](file="classics.pgn", game=1)
    assert out["files"] == [{"file": "classics.pgn", "games": 1}]
    assert out["headers"]["Variation"] == "Bishop's Gambit" and out["plies"] == 45
    assert out["moves"].startswith("1. e4 e5 2. f4 exf4 3. Bc4 Qh4+ 4. Kf1 b5") and out["moves"].endswith(
        "22. Qf6+ Nxf6 23. Be7# 1-0")
    assert out["final_position"] == {
        "fen": "r1bk3r/p2pBpNp/n4n2/1p1NP2P/6P1/3P4/P1P1K3/q5b1 b - - 1 23",
        "board": "8 r . b k . . . r\n7 p . . p B p N p\n6 n . . . . n . .\n5 . p . N P . . P\n"
                 "4 . . . . . . P .\n3 . . . P . . . .\n2 P . P . K . . .\n1 q . . . . . b .\n  a b c d e f g h",
        "to_move": "black", "last_move": "Be7#", "check": True, "end": "checkmate"}
    assert "position" not in out and "problems" not in out


def test_game_comments_and_variations(tools):
    out = tools["pgn_game"](file="classics.pgn", game=2)
    assert out["moves"].startswith(
        "{The Opera Game.} 1. e4 e5 2. Nf3 d6 3. d4 Bg4?! {Black pins the knight.} (3... exd4 4. Nxd4 (4. Qxd4)) "
        "4. dxe5 Bxf3")
    assert "9. Bg5 b5? 10. Nxb5! cxb5" in out["moves"] and "16. Qb8+! Nxb8 17. Rd8# 1-0" in out["moves"]
    bare = tools["pgn_game"](file="classics.pgn", game=2, comments=False, variations=False)["moves"]
    assert bare.startswith("1. e4 e5 2. Nf3 d6 3. d4 Bg4?! 4. dxe5 Bxf3 5. Qxf3")
    only_variations = tools["pgn_game"](file="classics.pgn", game=2, comments=False)["moves"]
    assert only_variations.startswith("1. e4 e5 2. Nf3 d6 3. d4 Bg4?! (3... exd4 4. Nxd4 (4. Qxd4)) 4. dxe5")


def test_move_numbers_after_variations_and_comments(plugin, games_module, pgn):
    game = next(pgn.read("1. e4 (1. d4 d5) e5 2. Nf3 {a comment} Nc6 3. Bb5 (3. Bc4 Bc5 (3... Nf6)) a6 *"))
    assert games_module.movetext(game.main, True, 1, True, True) == (
        "1. e4 (1. d4 d5) 1... e5 2. Nf3 {a comment} 2... Nc6 3. Bb5 (3. Bc4 Bc5 (3... Nf6)) 3... a6")
    assert games_module.movetext(game.main, True, 1, False, False) == "1. e4 e5 2. Nf3 Nc6 3. Bb5 a6"


def test_position_after_a_move(tools):
    out = tools["pgn_game"](file="classics.pgn", game=2, after_move=12)
    assert out["position"] == {
        "fen": "r3kb1r/p2nqppp/5n2/1B2p1B1/4P3/1Q6/PPP2PPP/2KR3R b kq - 2 12",
        "board": out["position"]["board"], "to_move": "black", "last_move": "O-O-O"}
    out = tools["pgn_game"](file="classics.pgn", game=2, after_move=3, side="black")
    assert out["position"]["last_move"] == "Bg4" and out["position"]["to_move"] == "white"
    assert out["position"]["fen"] == "rn1qkbnr/ppp2ppp/3p4/4p3/3PP1b1/5N2/PPP2PPP/RNBQKB1R w KQkq - 1 4"


def test_games_from_a_fen(tools):
    out = tools["pgn_game"](file="more.pgn", game=3, after_move=41, side="black")
    assert out["moves"] == "40... Kd7 41. e4 dxe3 42. Kf1 e2+ 43. Kf2 e1=N *"
    assert out["position"]["fen"] == "8/3k4/8/8/8/4p3/8/4K3 w - - 0 42" and out["position"]["last_move"] == "dxe3"
    assert out["final_position"]["fen"] == "8/3k4/8/8/8/8/5K2/4n3 w - - 0 44"


def test_illegal_moves_variants_and_bad_fens(plugin, tmp_path):
    path = _write(tmp_path / "odd.pgn", '1. e4 e5 2. Ke3 Nc6 *\n\n[Variant "Crazyhouse"]\n1. e4 d5 2. exd5 P@e4 *\n\n'
                                        '[FEN "8/8/8/8/8/8/8/8 w - - 0 1"]\n\n1. e4 *\n\n'
                                        '[FEN "4k3/8/8/8/8/8/8/4K3 b - - 0 12"]\n\n1. Ke7 *')
    tools = _tools(plugin, path)
    out = tools["pgn_game"](file="odd.pgn", game=1, after_move=1, side="black")
    assert out["positions_note"] == "move 2. Ke3: not legal here; positions stop there"
    assert out["final_position"]["last_move"] == "e5" and out["position"]["to_move"] == "white"
    assert tools["pgn_game"](file="odd.pgn", game=1, after_move=2)["error"] == (
        "game 1 has no position after move 2 for white (move 2. Ke3: not legal here; positions stop there)")
    crazy = tools["pgn_game"](file="odd.pgn", game=2)
    assert crazy["moves"] == "1. e4 d5 2. exd5 P@e4 *" and "final_position" not in crazy
    assert crazy["positions_note"] == "positions are not worked out for Crazyhouse games"
    assert tools["pgn_search"](result="*")["games"][1]["variant"] == "Crazyhouse"
    bad = tools["pgn_game"](file="odd.pgn", game=3)
    assert bad["positions_note"] == "the FEN tag cannot be used: a position needs one king of each colour"
    assert bad["moves"] == "1. e4 *"
    black = tools["pgn_game"](file="odd.pgn", game=4)
    assert black["moves"] == "12... Ke7 *" and black["final_position"]["fen"] == "8/4k3/8/8/8/8/8/4K3 w - - 1 13"


def test_game_problems_are_reported(plugin, tmp_path):
    tools = _tools(plugin, _write(tmp_path / "x.pgn", "1. e4 (1. d4 e5 *"))
    assert tools["pgn_game"](file="x.pgn", game=1)["problems"] == ["a variation is not closed",
                                                                   "the game has no result at its end"]


# --- Files, safety and limits ------------------------------------------------------------------------------

def test_files_folders_names_and_links(plugin, tmp_path):
    _write(tmp_path / "a/games.pgn", OPERA)
    _write(tmp_path / "a/sub/games.PGN", IMMORTAL)
    _write(tmp_path / "a/.hidden/x.pgn", OPERA)
    _write(tmp_path / "a/.x.pgn", OPERA)
    _write(tmp_path / "a/games.txt", OPERA)
    (tmp_path / "a/linked.pgn").symlink_to(_write(tmp_path / "elsewhere/x.pgn", OPERA))
    explicit = _write(tmp_path / "b/my games.cbv.txt", MORE)
    tools = _tools(plugin, tmp_path / "a", explicit, tmp_path / "a/games.pgn", tmp_path / "missing")
    out = tools["pgn_search"]()
    assert [(f["file"], f["games"]) for f in out["files"]] == [("games.pgn", 1), ("games.PGN", 1),
                                                               ("my games.cbv.txt", 3)]
    assert out["problems"] == [f"{tmp_path / 'missing'}: no such file or folder"]
    assert tools["pgn_game"](file="games.PGN", game=1)["headers"]["White"] == "Anderssen, Adolf"


def test_latin1_files(plugin, tmp_path):
    out = _tools(plugin, _write(tmp_path / "old.pgn", MORE.encode("latin-1")))["pgn_search"](player="tal")
    assert out["files"] == [{"file": "old.pgn", "games": 3, "read_as": "latin-1"}]
    assert out["games"][0]["white"] == "T\u00e1l, Mih\u00e1il"


def test_reads_nothing_but_pgn_files_and_writes_nothing(plugin, folder, monkeypatch):
    before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in folder.rglob("*") if p.is_file()}

    def no_network(*args, **kwargs):
        raise AssertionError("network used")
    monkeypatch.setattr(socket, "socket", no_network)
    monkeypatch.setattr(socket, "create_connection", no_network)
    tools = _tools(plugin, folder)
    assert tools["pgn_search"]()["total"] == 5
    assert tools["pgn_game"](file="classics.pgn", game=2, after_move=5)["position"]["last_move"] == "Qxf3"
    assert {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in folder.rglob("*") if p.is_file()} == before
    assert sorted(p.name for p in folder.rglob("*")) == ["classics.pgn", "club", "more.pgn", "notes.txt"]


def test_large_files_and_totals_are_bounded(plugin, games_module, tmp_path, monkeypatch):
    monkeypatch.setattr(games_module, "MAX_FILE_BYTES", 600)
    _write(tmp_path / "a/small.pgn", "1. e4 *")
    _write(tmp_path / "b/big.pgn", IMMORTAL + OPERA)
    out = _tools(plugin, tmp_path / "a", tmp_path / "b")["pgn_search"]()
    assert out["total"] == 1 and "larger than" in out["problems"][0]
    monkeypatch.setattr(games_module, "MAX_FILE_BYTES", 10_000)
    monkeypatch.setattr(games_module, "MAX_CALL_BYTES", 600)
    out = _tools(plugin, tmp_path / "a", tmp_path / "b")["pgn_search"]()
    assert out["total"] == 1 and "in all" in out["problems"][0]
    monkeypatch.setattr(games_module, "MAX_FILES", 1)
    out = _tools(plugin, tmp_path / "a", tmp_path / "b")["pgn_search"]()
    assert len(out["files"]) == 1 and "only the first 1 files" in out["problems"][0]


def test_matches_kept_are_capped(plugin, games_module, tmp_path, monkeypatch):
    monkeypatch.setattr(games_module, "MAX_MATCHES", 3)
    out = _tools(plugin, _write(tmp_path / "many.pgn", "1. e4 1-0\n" * 5 + "1. d4 0-1\n"))["pgn_search"](
        player="", moves="e4")
    assert out["total"] == 5 and len(out["games"]) == 3
    assert out["problems"] == ["5 games match; only the first 3 found are sorted and counted in the score and "
                               "openings: narrow the search"]


def test_reading_stops_after_the_time_limit(plugin, games_module, tmp_path, monkeypatch):
    monkeypatch.setattr(games_module, "MAX_SECONDS", -1)
    _write(tmp_path / "a.pgn", OPERA)
    _write(tmp_path / "b.pgn", OPERA)
    out = _tools(plugin, tmp_path)["pgn_search"]()
    assert out["total"] == 0
    assert out["problems"] == ["a.pgn and the files after it were not read: more than -1 s"]


def test_reading_stops_within_a_file_after_the_time_limit(plugin, games_module, pgn, tmp_path, monkeypatch):
    class Clock:
        def __init__(self, times):
            self.times = times

        def monotonic(self):
            return self.times.pop(0) if self.times else float("inf")
    monkeypatch.setattr(games_module, "clock", Clock([0.0, 0.0]))  # the start, and the check before the file
    monkeypatch.setattr(pgn, "time", Clock([]))  # out of time while the file is read
    out = _tools(plugin, _write(tmp_path / "a.pgn", OPERA))["pgn_search"]()
    assert out["total"] == 0 and out["problems"] == ["a.pgn: reading stopped: more than 60 s"]


def test_many_files_are_counted_in_one_row(plugin, tmp_path):
    for n in range(60):
        _write(tmp_path / f"g{n:02}.pgn", "1. e4 *")
    out = _tools(plugin, tmp_path)["pgn_search"](limit=1)
    assert out["files"] == [{"files": 60, "games": 60}] and out["total"] == 60


def test_long_answers_are_shortened(plugin, games_module, tmp_path):
    long_game = "1. e4 {" + "a long comment " * 20_000 + "} e5 *"
    out = _tools(plugin, _write(tmp_path / "long.pgn", long_game))["pgn_game"](file="long.pgn", game=1)
    assert len(json.dumps(out, ensure_ascii=False)) <= games_module.MAX_RESULT and "shortened" in out


def test_hostile_files_stay_fast(plugin, tmp_path):
    hostile = {
        "deep.pgn": "1. e4 " + "(1. d4 " * 100_000 + ")" * 100_000 + " *",
        "long.pgn": "1. Nf3 Nf6 2. Ng1 Ng8 " * 50_000 + "*",
        "junk.pgn": "\x00\x01&#" * 250_000,
        "comments.pgn": "1. e4 " + "{a} " * 250_000,
        "nags.pgn": "1. e4 " + "$1 " * 300_000,
        "parens.pgn": "1. e4 " + "() " * 300_000,
        "tags.pgn": '[A "b"]\n' * 100_000,
        "games.pgn": "1. e4 * " * 100_000,
        "unclosed.pgn": "1. e4 {" + "x" * 1_000_000,
        "brackets.pgn": "[" * 1_000_000,
    }
    folder = tmp_path / "hostile"
    for name, text in hostile.items():
        _write(folder / name, text)
    tools = _tools(plugin, folder)
    start = time.monotonic()
    found = tools["pgn_search"](player="zzz")
    listed = tools["pgn_search"](limit=100)
    shown = [tools["pgn_game"](file=name, game=1, after_move=2) for name in hostile]
    assert time.monotonic() - start < 60
    assert "error" not in found and "error" not in listed
    assert len(listed["files"]) == len(hostile)
    long = shown[list(hostile).index("long.pgn")]
    assert long["positions_note"] == "only the first 2000 moves are played through"
    assert long["position"]["fen"] == "rnbqkb1r/pppppppp/5n2/8/8/8/PPPPPPPP/RNBQKBNR b KQkq - 3 2"


# --- Real files -------------------------------------------------------------------------------------------

def _real_files():
    roots = [Path(p) for p in os.environ.get("PGN_CHESS_GAMES_REAL", "").split(os.pathsep) if p]
    return sorted({p for root in roots for p in ([root] if root.is_file() else root.rglob("*.pgn"))})


@pytest.mark.skipif(not _real_files(), reason="set PGN_CHESS_GAMES_REAL to compare real files with python-chess")
def test_real_files_agree_with_python_chess(pgn, games_module):
    chess_pgn = pytest.importorskip("chess.pgn")
    import io
    import logging
    logging.getLogger("chess.pgn").setLevel(logging.CRITICAL)
    defaults = {"?", "????.??.??", "*"}
    compared, positions, set_aside = 0, 0, 0

    def ours(line):
        counts, stack = [0, 0, 0], [line]
        while stack:
            current = stack.pop()
            counts[2] += len(current.comments)
            for node in current.moves:
                counts[0] += 1
                counts[1] += len(node.nags)
                counts[2] += len(node.comments)
                stack.extend(node.variations)
        return counts

    def theirs(game):
        counts, stack = [0, 0, len([c for c in game.comments if c.strip()])], list(game.variations)
        while stack:
            node = stack.pop()
            counts[0] += 1
            counts[1] += len(node.nags)
            counts[2] += len([c for c in node.comments + node.starting_comments if c.strip()])
            stack.extend(node.variations)
        return counts
    for path in _real_files():
        text, _ = games_module.decode(path.read_bytes())
        mine = list(pgn.read(text))
        stream, other = io.StringIO(text), []
        while (game := chess_pgn.read_game(stream)) is not None:
            other.append(game)
        assert len(mine) == len(other), path
        for a, b in zip(mine, other):
            where = (path.name, a.number)
            headers = {k: v for k, v in b.headers.items()
                       if k in a.headers or not (v in defaults or (k == "Result" and v == a.result))}
            assert headers == a.headers, where
            assert ours(a.main) == theirs(b), where
            if a.headers.get("Variant", "").strip().lower() not in games_module.STANDARD:
                set_aside += 1
                continue
            played = games_module.replay(a)
            position, fens, sans = b.board(), [], []
            fens.append(position.fen())
            for move in b.mainline_moves():
                sans.append(position.san(move))
                position.push(move)
                fens.append(position.fen())
            assert [p.fen() for p in played["positions"]] == fens, where
            assert bool(played.get("error")) == bool(b.errors), where
            if not b.errors:
                assert played["played"] == sans, where
                end = games_module._describe(played["positions"][-1], None).get("end")
                assert end == ("checkmate" if position.is_checkmate() else "stalemate"
                               if position.is_stalemate() else None), where
            positions += len(fens)
            compared += 1
    print(f"\n{compared} games and {positions} positions agree with python-chess; {set_aside} variant games set aside")
    assert compared
