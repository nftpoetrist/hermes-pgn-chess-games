"""PGN chess game collections for Hermes: find games and players' scores, and see any position, read-only.

Configure ``plugins.entries.pgn-chess-games.settings.paths`` with .pgn files or folders holding them (see
README.md). The plugin registers two fixed tools, offered to the model only while a path is configured.
Everything is read locally with the standard library; nothing is written and nothing goes over the network.
"""
from __future__ import annotations

import json
import logging

from . import games, pgn, schemas

logger = logging.getLogger(__name__)

TOOLSET = "pgn_chess_games"
MAX_ARGUMENT_CHARS = 200


class _BadArgument(ValueError):
    pass


def _text(args: dict, keys: tuple[str, ...]) -> dict[str, str]:
    out = {}
    for key in keys:
        value = args.get(key)
        if value is None or (isinstance(value, str) and not value.strip()):
            continue
        if not isinstance(value, str) or len(value) > MAX_ARGUMENT_CHARS:
            raise _BadArgument(f"{key} must be text of at most {MAX_ARGUMENT_CHARS} characters")
        out[key] = value.strip()
    return out


def _number(args: dict, key: str, default: int | None, low: int, high: int) -> int | None:
    value = args.get(key)
    if value is None:
        return default
    if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
        raise _BadArgument(f"{key} must be an integer from {low} to {high}")
    return value


def _flag(args: dict, key: str, default: bool) -> bool:
    value = args.get(key)
    if value is None:
        return default
    if not isinstance(value, bool):
        raise _BadArgument(f"{key} must be true or false")
    return value


def register(ctx):
    def paths():
        return games.configured_paths(ctx.get_config("paths", default=[]))

    def library(file):
        chosen = paths()
        if not chosen:
            raise games.SettingsError("no paths are configured (plugins.entries.pgn-chess-games.settings.paths)")
        return games.Library(chosen, file)

    def search(args):
        wanted: dict = _text(args, ("player", "white", "black", "event", "site", "opening", "eco", "result", "moves"))
        if "result" in wanted and wanted["result"] not in pgn.RESULTS:
            raise _BadArgument("result must be one of: " + ", ".join(pgn.RESULTS))
        if "eco" in wanted:
            try:
                games.eco_range(wanted["eco"])
            except ValueError as exc:
                raise _BadArgument(str(exc)) from None
        for key in ("year_from", "year_to"):
            if (value := _number(args, key, None, 0, 9999)) is not None:
                wanted[key] = value
        limit, offset = _number(args, "limit", 20, 1, 100), _number(args, "offset", 0, 0, 10_000_000)
        return games.search(library(_text(args, ("file",)).get("file")), wanted, limit, offset)

    def game(args):
        file = _text(args, ("file",)).get("file")
        if not file:
            raise _BadArgument("file is required: the file name pgn_search gives")
        number = _number(args, "game", None, 1, 10_000_000)
        if number is None:
            raise _BadArgument("game is required: the game's number in the file, from pgn_search")
        after = _number(args, "after_move", None, 1, 10_000)
        side = args.get("side") or "white"
        if side not in ("white", "black"):
            raise _BadArgument("side must be white or black")
        return games.show(library(file), file, number, _flag(args, "comments", True), _flag(args, "variations", True),
                          (after, side) if after is not None else None)

    def handler(name, work):
        def handle(args: dict, **kwargs) -> str:
            try:
                result = work(args or {})
            except (_BadArgument, games.SettingsError, games.LookupFailed) as exc:
                result = {"error": str(exc)}
            except Exception as exc:
                logger.warning("%s failed: %s", name, exc)
                result = {"error": f"{name} failed: {exc}"}
            return json.dumps(result, ensure_ascii=False)
        return handle

    def available() -> bool:
        try:
            return bool(paths())
        except games.SettingsError:
            return False

    for name, schema, work, description in (
        ("pgn_search", schemas.PGN_SEARCH, search, "Find chess games in PGN files"),
        ("pgn_game", schemas.PGN_GAME, game, "Show a chess game and its positions"),
    ):
        ctx.register_tool(name=name, toolset=TOOLSET, schema=schema, handler=handler(name, work),
                          check_fn=available, description=description)
