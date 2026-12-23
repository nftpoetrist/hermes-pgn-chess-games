"""Tool schemas the model reads."""

from . import pgn

PGN_SEARCH = {
    "name": "pgn_search",
    "description": (
        "Find chess games in the user's PGN files (game collections exported from ChessBase, Lichess, Chess.com, "
        "SCID, tournament bulletins and engines) by player, colour, event, site, opening name or ECO code, result, "
        "years and first moves; newest first. With a player, also that player's score with White and with Black, "
        "and the most played openings. Words match regardless of case and accents. Read-only."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "player": {"type": "string", "description": "Words of a player's name, with either colour."},
            "white": {"type": "string", "description": "Words of the name of the player with White."},
            "black": {"type": "string", "description": "Words of the name of the player with Black."},
            "event": {"type": "string", "description": "Words of the event, such as a tournament."},
            "site": {"type": "string", "description": "Words of the site, such as a city or a web address."},
            "opening": {"type": "string", "description": "Words of the Opening or Variation tag, such as sicilian najdorf."},
            "eco": {"type": "string", "description": "An ECO code (B90), its start (B9) or a range (B20-B99)."},
            "result": {"type": "string", "enum": list(pgn.RESULTS)},
            "year_from": {"type": "integer", "minimum": 0, "maximum": 9999},
            "year_to": {"type": "integer", "minimum": 0, "maximum": 9999},
            "moves": {"type": "string", "description": "The first moves of the main line, such as 1. e4 c5 2. Nf3 d6."},
            "file": {"type": "string", "description": "Only this .pgn file, named as the results list it."},
            "limit": {"type": "integer", "minimum": 1, "maximum": 100, "description": "Default 20."},
            "offset": {"type": "integer", "minimum": 0, "description": "Pass next_offset back to read on."},
        },
    },
}

PGN_GAME = {
    "name": "pgn_game",
    "description": (
        "One chess game from the user's PGN files: all its tags, its moves with comments, annotations and "
        "variations, and its final position as FEN and as a board. With after_move, also the position after that "
        "move (the moves are played through by the rules of chess, so an illegal move in the file is reported)."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "file": {"type": "string", "description": "The file, as pgn_search names it."},
            "game": {"type": "integer", "minimum": 1, "description": "The game's number in the file, from pgn_search."},
            "after_move": {"type": "integer", "minimum": 1, "description": "Show the position after this move."},
            "side": {"type": "string", "enum": ["white", "black"],
                     "description": "Whose move after_move means. Default white."},
            "comments": {"type": "boolean", "description": "Include comments. Default true."},
            "variations": {"type": "boolean", "description": "Include variations. Default true."},
        },
        "required": ["file", "game"],
    },
}
