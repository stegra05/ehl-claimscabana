"""How much of a charge above t the field pays, fitted on reviewed games.

A charge above t is rejected by every reviewer whose limit is tight and paid by every
reviewer whose limit is loose. The loose share is not a property of our estimate but of the
field, and it has been growing as more teams started submitting: 1.6 of 16 reviewers paid a
fraud charge in game 1, 4.1 of 16 in game 6.

Model: a share q of reviewers has a limit b that clears the item's plausible value, with
log b = log m + N(bias, sd^2) around the field's own price level m for that item. Then

    P(a fraud charge a is paid) = q * P(b >= a) = q * Phi((bias - log(a / m)) / sd)

Fitted by maximum likelihood on every fraud charge of every team (binomial over the 16
reviewers). Over the 27 reviewed games that is q = 0.42, bias = +0.25, sd = 0.85: 26% of
reviewers pay a charge at the field's price level, 4% pay four times that. The share has kept
growing as the field loosened; on games 1 to 6 it was q = 0.32. A constant rate fits 48 log
likelihood units worse, and it would make the benchmark reward arbitrarily large charges.

This is the one calibrated view of the field. c2f/bench.py settles fraud income with it and
c2f/backtest.py settles the pricing constants with it, so a benchmark and a sweep can never
disagree about what the field pays.
"""

import json
import math
from functools import cache
from pathlib import Path

import numpy as np
from scipy.optimize import minimize
from scipy.stats import norm

DATA = Path(__file__).resolve().parent.parent / "data"


def games_path() -> Path:
    """Resolved per call, not at import: the play loop runs for hours and review_finished()
    creates out/games.jsonl partway through it. c2f/backtest.py reads the log through this so
    the harness and the field model can never end up on different files.
    """
    live = Path("out/games.jsonl")
    return live if live.exists() else DATA / "games.jsonl"


MIN_CHARGES = 20
# Cautious prior before enough games are on record: a fifth of the field pays at price level.
DEFAULT = (0.20, 0.0, 0.8)


class Field:
    """The field's willingness to pay a charge above t, relative to the item's price level."""

    def __init__(self, q: float, bias: float, sd: float) -> None:
        self.q, self.bias, self.sd = q, bias, sd

    def rate(self, a: float, anchor: float) -> float:
        """Share of reviewers that pays a fraud charge a on an item worth about anchor."""
        if a <= 0 or anchor <= 0:
            return 0.0
        return float(self.q * norm.sf(math.log(a / anchor), loc=self.bias, scale=self.sd))

    def as_dict(self) -> dict:
        return {"q": round(self.q, 3), "bias": round(self.bias, 3), "sd": round(self.sd, 3)}


def observations(exclude_game: int | None = None) -> list[tuple[float, int, int, float]]:
    """(charge, accepting reviewers, reviewers, field price level) per fraud charge."""
    out = []
    games = games_path()
    if not games.exists():
        return out
    for line in games.read_text().splitlines():
        g = json.loads(line)
        if g["game_id"] == exclude_game:
            continue
        charges: dict[str, list[float]] = {}
        for team in g["teams"].values():
            for pos, it in team["items"].items():
                if it["a"]:
                    charges.setdefault(pos, []).append(it["a"])
        for team in g["teams"].values():
            for pos, it in team["items"].items():
                if it["verdict"] == "fraud" and it["a"]:
                    out.append(
                        (
                            it["a"],
                            len(it["accepted_by"]),
                            g["n_opp"],
                            float(np.median(charges[pos])),
                        )
                    )
    return out


def fit(exclude_game: int | None = None) -> Field:
    """Refitted whenever a game is reviewed: the play loop runs for hours and the field moves."""
    games = games_path()
    stamp = games.stat().st_mtime_ns if games.exists() else 0
    return _fit(exclude_game, str(games), stamp)


@cache
def _fit(exclude_game: int | None, _path: str, _stamp: int) -> Field:
    obs = observations(exclude_game)
    if len(obs) < MIN_CHARGES:
        return Field(*DEFAULT)
    x = np.array([math.log(a / m) for a, _, _, m in obs])
    k = np.array([k for _, k, _, _ in obs], dtype=float)
    n = np.array([n for _, _, n, _ in obs], dtype=float)

    def nll(par: np.ndarray) -> float:
        q, bias, sd = par
        if not (0.01 < q < 0.95 and 0.05 < sd < 3.0):
            return 1e9
        p = np.clip(q * norm.sf(x, loc=bias, scale=sd), 1e-6, 1 - 1e-6)
        return float(-(k * np.log(p) + (n - k) * np.log(1 - p)).sum())

    best = None
    for start in ((0.2, 0.0, 0.6), (0.3, 0.4, 1.0), (0.5, -0.2, 0.3)):
        r = minimize(nll, start, method="Nelder-Mead")
        if best is None or r.fun < best.fun:
            best = r
    return Field(*best.x)


def by_game() -> dict[int, float]:
    """Share of fraud charges paid, per game, for the trend."""
    out: dict[int, list[float]] = {}
    games = games_path()
    if not games.exists():
        return out
    for line in games.read_text().splitlines():
        g = json.loads(line)
        for team in g["teams"].values():
            for it in team["items"].values():
                if it["verdict"] == "fraud" and it["a"]:
                    out.setdefault(g["game_id"], []).append(len(it["accepted_by"]) / g["n_opp"])
    return {g: sum(v) / len(v) for g, v in out.items()}


if __name__ == "__main__":
    f = fit()
    print(f"field model, all games: {f.as_dict()}")
    for mult in (0.5, 1.0, 1.5, 2.0, 4.0):
        print(f"  charge at {mult:>4.1f}x the field price level: {f.rate(mult, 1.0):.3f} paid")
    print()
    for g, r in sorted(by_game().items()):
        print(f"  game {g}: {r:.3f} of reviewers paid a fraud charge")
