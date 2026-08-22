"""One current view of reviewed game history.

Committed records seed a fresh checkout. Live records override them by game id as soon as
``out/games.jsonl`` appears, so a long-running play session never freezes on its import-time
view and never loses the committed prefix when the live file contains only newer games.
"""

from __future__ import annotations

import json
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
COMMITTED_GAMES = DATA / "games.jsonl"
LIVE_GAMES = Path("out/games.jsonl")


class HistoryError(ValueError):
    """A history file exists but is not valid JSONL game history."""


def _scan_jsonl(path: Path) -> tuple[list[dict], list[int]]:
    if not path.exists():
        return [], []
    records = []
    invalid_lines = []
    for line_number, line in enumerate(path.read_text().splitlines(), 1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            invalid_lines.append(line_number)
            continue
        if not isinstance(record, dict) or "game_id" not in record:
            invalid_lines.append(line_number)
            continue
        records.append(record)
    return records, invalid_lines


def read_jsonl(path: Path, strict: bool = False) -> list[dict]:
    records, invalid_lines = _scan_jsonl(path)
    if strict and invalid_lines:
        raise HistoryError(f"{path}:{invalid_lines[0]}: invalid JSONL game record")
    return records


def reviewed_games(committed: Path = COMMITTED_GAMES, live: Path = LIVE_GAMES) -> list[dict]:
    """Committed history plus live history, with the live record winning by game id."""
    by_game = {record["game_id"]: record for record in read_jsonl(committed)}
    by_game.update({record["game_id"]: record for record in read_jsonl(live)})
    return [by_game[game_id] for game_id in sorted(by_game)]


def snapshot(committed: Path = COMMITTED_GAMES, live: Path = LIVE_GAMES) -> dict:
    """Small reproducibility record of the history visible to a decision."""
    games = reviewed_games(committed, live)
    sources = []
    for path in (committed, live):
        if path.exists():
            stat = path.stat()
            records, invalid_lines = _scan_jsonl(path)
            sources.append(
                {
                    "path": str(path),
                    "size": stat.st_size,
                    "mtime_ns": stat.st_mtime_ns,
                    "valid_records": len(records),
                    "invalid_lines": invalid_lines,
                }
            )
    ids = [game["game_id"] for game in games]
    committed_ids = {game["game_id"] for game in read_jsonl(committed)}
    live_ids = {game["game_id"] for game in read_jsonl(live)}
    return {
        "sources": sources,
        "game_ids": ids,
        "latest_game": ids[-1] if ids else None,
        "live_overrides": sorted(committed_ids & live_ids),
    }
