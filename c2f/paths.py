"""Where the game and run logs live.

out/ is the live authority and data/ the committed snapshot, so a fresh clone can still
calibrate. Both resolve per call and never at import: c2f/run.py's play loop holds these
modules for hours and review_finished() creates out/games.jsonl partway through a session
that started without it, which used to pin the readers to the stale snapshot for the whole
session (docs/decisions.md 53).
"""

from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
GAMES_LOG = Path("out/games.jsonl")  # the append target of c2f/review.py
RUNS_LOG = Path("out/runs.jsonl")  # the append target of c2f/run.py


def games_path() -> Path:
    return GAMES_LOG if GAMES_LOG.exists() else DATA / "games.jsonl"


def runs_path() -> Path:
    return RUNS_LOG if RUNS_LOG.exists() else DATA / "runs.jsonl"
