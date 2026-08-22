"""Settle a pricing policy against the games that have already been played.

For every reviewed item we know what the field charged, what it paid and what it rejected, so a
candidate `a` and `b` can be scored against the real opposition instead of a simulated one:

  income   n * a * [P(a <= t) + (1 - P(a <= t)) * r(a)]
  cost     per incoming charge x: x when x <= b, 1.5x when x > b and x was fair, else 0

`P(a <= t)` comes from the bracket the field proved, log-linear between the bounds. `r(a)` is
the share of reviewers that pays a fraud charge of that size, fitted on the other games: a
charge above `t` is not worthless, roughly a fifth of the field pays it, and scoring it 0 makes
a sweep prefer arbitrarily large charges.

Two rules keep the numbers honest, both learned by getting them wrong:
  - bounds come from the other teams only, so a policy cannot move its own yardstick;
  - an item nobody ever charged above is closed at `t_hi = t_lo * 1.61`, the measured ratio,
    rather than left open and credited half the income at any charge (decision 23).

  uv run python -m c2f.backtest                 the shipped policy against what we submitted
  uv run python -m c2f.backtest --games 8 10    restrict to some games
"""

import argparse
import json
import math
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import numpy as np
from scipy.optimize import minimize
from scipy.stats import norm

from c2f import calibrate, pricing
from c2f.models import Estimate, LineItem, Submission

DATA = Path(__file__).resolve().parent.parent / "data"
GAMES = Path("out/games.jsonl") if Path("out/games.jsonl").exists() else DATA / "games.jsonl"
# Ratio between the two bounds on the items where both are known, geometric mean over the
# reviewed games. Closes the bracket on items nobody ever charged above.
HI_RATIO = 1.61
MIN_FRAUD_CHARGES = 20
DEFAULT_FIELD = (0.20, 0.0, 0.8)  # cautious prior: a fifth of the field pays at price level
FIELD_STARTS = ((0.2, 0.0, 0.6), (0.3, 0.4, 1.0), (0.5, -0.2, 0.3))


@dataclass
class Item:
    """One reviewed line item: what we believed, what the field proved, what it sent us."""

    game: int
    position: int
    opponents: int
    description: str
    unit: str  # the calibration keys its finest shifts on trade x unit, so replay needs it
    quantity: float
    estimate: Estimate | None  # None when the pipeline produced nothing for this item
    t_lo: float
    t_hi: float | None
    incoming: list[tuple[float, str]]  # (charge, "fair" | "fraud") from every other team
    submitted: tuple[float, float]  # what we actually sent, for the replay baseline

    @property
    def bracket(self) -> tuple[float, float]:
        if self.t_lo <= 0:
            return 0.0, 0.0  # nobody was ever paid for it: treat as uncovered, t = 0
        return self.t_lo, self.t_hi or self.t_lo * HI_RATIO


def load(games: list[int] | None = None) -> list[Item]:
    rows: list[Item] = []
    for line in GAMES.read_text().splitlines():
        game = json.loads(line)
        if games and game["game_id"] not in games:
            continue
        us = game["team"]
        for it in game["items"]:
            lo, hi = 0.0, math.inf
            for team, record in game["teams"].items():
                other = record["items"].get(str(it["position"]))
                if team == us or not other or not other["a"]:
                    continue
                if other["verdict"] == "fair":
                    lo = max(lo, other["a"])
                elif other["verdict"] == "fraud":
                    hi = min(hi, other["a"])
            estimate = None
            if it.get("median") is not None and it.get("p_covered") is not None:
                estimate = Estimate(
                    position=it["position"],
                    p_covered=it["p_covered"],
                    median=it["median"],
                    sigma=it.get("sigma") or calibrate.DEFAULT_SPREAD,
                    stated_value=it["stated_value"],
                    kind=it.get("kind") or "service",
                    # the trade was not always logged; recover it the way the live path does
                    trade=calibrate.infer_trade(it.get("description", ""), it.get("trade", "")),
                )
            rows.append(
                Item(
                    game=game["game_id"],
                    position=it["position"],
                    opponents=game["n_opp"],
                    description=it["description"],
                    unit=it.get("unit") or "",
                    quantity=it.get("quantity") or 1.0,
                    estimate=estimate,
                    t_lo=lo,
                    t_hi=None if hi == math.inf else hi,
                    incoming=[
                        (x["a"] or 0.0, x["verdict"]) for x in it["incoming"] if (x["a"] or 0) > 0
                    ],
                    submitted=(it["a"] or 0.0, it["b"] or 0.0),
                )
            )
    return rows


class Field:
    """How much of a charge above `t` the field pays, relative to the item's price level."""

    def __init__(self, q: float, bias: float, sd: float) -> None:
        self.q, self.bias, self.sd = q, bias, sd

    def rate(self, charge: float, anchor: float) -> float:
        if charge <= 0 or anchor <= 0:
            return 0.0
        return float(self.q * norm.sf(math.log(charge / anchor), loc=self.bias, scale=self.sd))

    def as_dict(self) -> dict:
        return {"q": round(self.q, 3), "bias": round(self.bias, 3), "sd": round(self.sd, 3)}


def fit_field(exclude_game: int | None = None) -> Field:
    """Maximum likelihood over every fraud charge of every team, binomial over the reviewers.

    Cached against the log's mtime: a sweep refits this per game per candidate policy.
    """
    stamp = GAMES.stat().st_mtime_ns if GAMES.exists() else 0
    return _fit_field(exclude_game, str(GAMES), stamp)


@cache
def _fit_field(exclude_game: int | None, _path: str, _stamp: int) -> Field:
    charges, accepted, reviewers = [], [], []
    for line in GAMES.read_text().splitlines():
        game = json.loads(line)
        if game["game_id"] == exclude_game:
            continue
        level: dict[str, list[float]] = {}
        for record in game["teams"].values():
            for position, it in record["items"].items():
                if it["a"]:
                    level.setdefault(position, []).append(it["a"])
        for record in game["teams"].values():
            for position, it in record["items"].items():
                if it["verdict"] == "fraud" and it["a"]:
                    charges.append(math.log(it["a"] / float(np.median(level[position]))))
                    accepted.append(len(it["accepted_by"]))
                    reviewers.append(game["n_opp"])
    if len(charges) < MIN_FRAUD_CHARGES:
        return Field(*DEFAULT_FIELD)
    x, k, n = np.array(charges), np.array(accepted, float), np.array(reviewers, float)

    def nll(par: np.ndarray) -> float:
        q, bias, sd = par
        if not (0.01 < q < 0.95 and 0.05 < sd < 3.0):
            return 1e9
        p = np.clip(q * norm.sf(x, loc=bias, scale=sd), 1e-6, 1 - 1e-6)
        return float(-(k * np.log(p) + (n - k) * np.log(1 - p)).sum())

    best = min((minimize(nll, s, method="Nelder-Mead") for s in FIELD_STARTS), key=lambda r: r.fun)
    return Field(*best.x)


def p_fair(charge: float, item: Item) -> float:
    lo, hi = item.bracket
    if charge <= 0:
        return 1.0
    if lo <= 0:
        return 0.0
    if charge <= lo:
        return 1.0
    if charge >= hi:
        return 0.0
    return 1.0 - math.log(charge / lo) / math.log(hi / lo)


def income(charge: float, item: Item, field: Field) -> float:
    if charge <= 0:
        return 0.0
    fair = p_fair(charge, item)
    anchor = item.bracket[0] or (item.estimate.median if item.estimate else 0.0)
    return item.opponents * charge * (fair + (1 - fair) * field.rate(charge, anchor))


def cost(limit: float, item: Item) -> float:
    total = 0.0
    for charge, verdict in item.incoming:
        if charge <= limit:
            total += charge
        elif verdict == "fair":
            total += 1.5 * charge
    return total


def shipped(items: list[Item], cal: calibrate.Calibration) -> dict[int, Submission]:
    """What `c2f.pricing.decide` submits for one game, given calibrated estimates.

    Priced per game, because `decide` looks at the whole case to spot an uninsured one.
    """
    priced = [
        cal.apply(
            i.estimate,
            LineItem(
                position=i.position,
                description=i.description,
                quantity=i.quantity,
                unit=i.unit,
            ),
        )
        for i in items
        if i.estimate
    ]
    by_position = {s.position: s for s in pricing.decide(priced, cal.spread)}
    return by_position


def evaluate(rows: list[Item], policy=None, walk_forward: bool = True) -> dict:
    """Net money of a policy. With walk_forward, each game is priced by a calibration and a
    field model fitted only on the other games.

    `policy` maps (Item, Calibration) to (a, b). None means the shipped `pricing.decide`.
    """
    income_total = cost_total = 0.0
    per_game: dict[int, float] = {}
    for game in sorted({r.game for r in rows}):
        cal = calibrate.calibration(exclude_game=game if walk_forward else None)
        field = fit_field(exclude_game=game if walk_forward else None)
        here = [r for r in rows if r.game == game]
        default = shipped(here, cal) if policy is None else {}
        for item in here:
            if policy is not None:
                a, b = policy(item, cal)
            else:
                sub = default.get(item.position)
                a, b = (sub.charge, sub.limit) if sub else (0.0, 0.0)
            got, paid = income(a, item, field), cost(b, item)
            income_total += got
            cost_total += paid
            per_game[game] = per_game.get(game, 0.0) + got - paid
    return {
        "income": income_total,
        "cost": cost_total,
        "net": income_total - cost_total,
        "per_game": per_game,
    }


def replay(rows: list[Item]) -> dict:
    """What the numbers we actually sent earned, settled the same way."""
    field = fit_field()
    got = sum(income(r.submitted[0], r, field) for r in rows)
    paid = sum(cost(r.submitted[1], r) for r in rows)
    return {"income": got, "cost": paid, "net": got - paid}


def report(rows: list[Item], label: str, result: dict, base: dict | None = None) -> None:
    delta = f"{result['net'] - base['net']:>+11.0f}" if base else " " * 11
    print(
        f"{label:<40}{result['income']:>11.0f}{result['cost']:>11.0f}{result['net']:>11.0f}{delta}"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--games", type=int, nargs="*")
    args = parser.parse_args()
    rows = load(args.games)
    field = fit_field()
    print(f"{len(rows)} items over {len({r.game for r in rows})} games, log {GAMES}")
    print(f"calibration {calibrate.calibration().as_dict()}")
    print(f"field       {field.as_dict()}\n")
    print(f"{'policy':<40}{'income':>11}{'cost':>11}{'net':>11}{'vs live':>11}")
    base = replay(rows)
    report(rows, "replay of what we submitted", base)
    report(rows, "submit nothing", evaluate(rows, lambda i, c: (0.0, 0.0)), base)
    oracle = {
        "income": sum(income(r.t_lo, r, field) for r in rows),
        "cost": sum(cost(r.t_lo, r) for r in rows),
    }
    oracle["net"] = oracle["income"] - oracle["cost"]
    report(rows, "oracle: a = b = t_lo", oracle, base)
    report(rows, "shipped policy (walk forward)", evaluate(rows), base)


if __name__ == "__main__":
    main()
