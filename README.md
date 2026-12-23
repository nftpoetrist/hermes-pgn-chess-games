# hermes-pgn-chess-games

A [Hermes Agent](https://github.com/NousResearch/hermes-agent) plugin for **chess game collections in PGN**
(Portable Game Notation): the files that ChessBase, SCID, Lichess, Chess.com, tournament bulletins and chess
engines export. The agent can find games by player, opening, event, result, year or first moves, give a
player's score with White and with Black, and show any game with its comments and variations and the
position after any move.

Everything is read on your machine, read-only, with Python's standard library. The moves are played through
by the rules of chess, so the plugin can give positions as FEN and as a board. This plugin is not affiliated
with any of the programs or sites named here.

## Tools

| Tool | What it does |
|---|---|
| `pgn_search` | Games by player (with either colour), White, Black, event, site, opening name or ECO code (`B90`, `B9`, `B20-B99`), result, years and first moves (`1. e4 c5 2. Nf3`), newest first. Each game has its file and number, players, ratings, result, date, event, round, ECO, opening and length. With a player, also that player's wins, draws and losses with White and with Black and the points scored. With more than one game, also the most played openings. |
| `pgn_game` | One game: all its tags, its moves with comments, annotations (`!`, `?!`, `$14`) and variations, and its final position. With `after_move` (and `side`), also the position after that move. Each position has its FEN, a text board, the side to move, the last move, and whether it is check, checkmate or stalemate. |

Questions they answer: "How did I do with the Sicilian this year?", "What is Anna's score with Black?",
"Show me game 12 of the club championship", "What was the position after 23...Rxe4?", "Which games in my
files started 1. d4 Nf6 2. c4 e6?"

They are offered to the model only while at least one path is configured.

## Install

```bash
hermes plugins install pgn-chess-games --enable
```

## Configure

```yaml
plugins:
  entries:
    pgn-chess-games:
      settings:
        paths:                  # .pgn files, or folders to look in
          - ~/chess/games
          - ~/Downloads/lichess_mygames.pgn
```

A file named in `paths` is read whatever its name. In a folder and its subfolders, the files read are those
ending in `.pgn`. Hidden folders, hidden files and symbolic links are skipped, and a file reached by two paths
is read once. When two files share a name, the second is numbered, as in `games (2).pgn`.

## How it reads PGN

By the [PGN standard](https://github.com/fsmosca/PGN-Standard/blob/master/PGN-Standard.txt):

- A game is its tag pairs (`[White "Carlsen, Magnus"]`) and its movetext. It ends at its result (`1-0`,
  `0-1`, `1/2-1/2`, `*`), or where the next game's tags begin.
- Comments in braces and after `;`, NAGs (`$1`) and move suffixes (`!`, `?!`), and variations in parentheses
  nested to any depth up to 50 are kept. Lines starting with `%` are skipped.
- Moves are in SAN (`Nbd7`, `exd8=Q+`, `O-O`), also with `0-0` castling, without `=` before a promotion,
  in long algebraic notation (`e2e4`, `e1g1`), and with null moves (`--`, `Z0`).
- A game may start from a position given in its `FEN` tag. Games of other variants (`[Variant "Crazyhouse"]`,
  Chess960 and others) are listed and shown, but their positions are not worked out.
- The main line is played through by the rules of chess: castling and its rights, en passant, promotion,
  check, checkmate and stalemate. An illegal move is reported, and the positions stop there.
- Files are read as UTF-8, or as Latin-1 when they are not valid UTF-8, as older files are (the result says so).
- Names match regardless of case and accents: `tal` finds `Tál, Mihail`.
- Problems in a file (an unclosed comment or variation, a stray character, a missing result) are reported with
  the game, and reading goes on.

## Limits

Each call reads at most 500 files, 64 MB per file and 256 MB in all, for at most 60 seconds, and answers with
at most about 120,000 characters; anything left out is reported. A game keeps at most 100,000 moves, comments,
NAGs and variations, and the first 2,000 moves of its main line are played through. A search sorts and scores
at most 50,000 matching games and says how many more there are. Nothing is kept between calls.

## Tests

```bash
python -m pytest -c tests/pytest.ini tests
```

Set `PGN_CHESS_GAMES_REAL` to .pgn files or folders to also read real files and compare every game with the
[`chess`](https://pypi.org/project/chess/) package (python-chess 2.0): the number of games, every tag, the
number of moves, NAGs and comments in the main line and all variations, the FEN of every position of the main
line, every move in SAN, and checkmate and stalemate at the end. On python-chess's own test files, four
Lichess broadcasts, Lichess studies and 1,500 random games with many castlings, en passant captures and
promotions (2,241 games), all 472,149 positions agree. 17 games of other variants are set aside.

## License

MIT
