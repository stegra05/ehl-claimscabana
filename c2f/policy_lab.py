"""Walk-forward laboratory and promotion gates for mathematical policies.

Run off-clock with ``python -m c2f.policy_lab``. No function in this module is imported by
the live submission path. Every replay for game g fits exclusively on games before g.
"""

from __future__ import annotations

import json
import math
import statistics
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
from scipy.stats import t as student_t

from c2f import calibrate, monte_carlo, pricing
from c2f.models import Estimate, LineItem, Submission
from c2f.risk import RiskModel

GAMES = Path("out/games.jsonl")
MIN_TRAIN_GAMES = 3
MIN_EVAL_GAMES = 4
MIN_EVAL_ITEMS = 20
MIN_WIN_RATE = 0.6
CONFIDENCE = 0.8
MAX_RELATIVE_DRAWDOWN = 0.25


@dataclass(frozen=True)
class Gate:
    promoted: bool
    games: int
    items: int
    mean_gain: float
    lower_confidence_gain: float
    win_rate: float
    worst_gain: float
    reason: str


def load_history(path: Path = GAMES) -> list[dict]:
    if not path.exists():
        return []
    games = []
    for line in path.read_text().splitlines():
        try:
            game = json.loads(line)
            if game.get("items"):
                games.append(game)
        except (json.JSONDecodeError, TypeError):
            continue
    return sorted(games, key=lambda game: game["game_id"])


def _calibration(games: list[dict]) -> calibrate.Calibration:
    groups: dict[str, list[float]] = {}
    for game in games:
        for item in game.get("items", []):
            residual = calibrate.residual(item)
            if residual is not None:
                groups.setdefault(item.get("kind") or "service", []).append(residual)
    shifts = {
        kind: float(np.clip(statistics.median(values), -calibrate.MAX_SHIFT, calibrate.MAX_SHIFT))
        for kind, values in groups.items()
        if len(values) >= calibrate.MIN_ITEMS
    }
    centred = [value - shifts.get(kind, 0.0) for kind, values in groups.items() for value in values]
    spread = (
        math.sqrt(sum(value * value for value in centred) / len(centred))
        if centred
        else pricing.DEFAULT_SPREAD
    )
    return calibrate.Calibration(shifts, spread)


def _inputs(game: dict) -> tuple[list[Estimate], list[LineItem]]:
    estimates, items = [], []
    for row in game.get("items", []):
        if any(row.get(name) is None for name in ("median", "p_covered", "sigma")):
            continue
        estimates.append(
            Estimate(
                position=row["position"],
                p_covered=row["p_covered"],
                median=row["median"],
                sigma=row["sigma"],
                stated_value=row.get("stated_value"),
                kind=row.get("kind") or "service",
            )
        )
        items.append(
            LineItem(
                position=row["position"],
                description=row.get("description") or "",
                quantity=1,
                unit="",
            )
        )
    return estimates, items


def candidates(
    raw: list[Estimate], items: list[LineItem], cal: calibrate.Calibration, history: list[dict]
) -> tuple[list[Submission], dict[str, list[Submission]]]:
    baseline_estimates = [cal.apply(estimate) for estimate in raw]
    baseline = pricing.decide(baseline_estimates, cal.spread)
    risk = RiskModel.fit(history)
    by_item = {item.position: item for item in items}
    contextual = [risk.adjust(estimate, by_item[estimate.position]).estimate for estimate in raw]
    alternatives = {
        "contextual": pricing.decide(contextual, cal.spread),
        "robust_mc": monte_carlo.decide_robust(baseline_estimates, spread=cal.spread),
        "contextual_robust": monte_carlo.decide_robust(contextual, spread=cal.spread),
    }
    return baseline, alternatives


def _p_fair(item: dict, charge: float) -> float:
    lo = item.get("t_lo") or 0.0
    hi = item.get("t_hi")
    if charge <= 0 or lo <= 0:
        return 0.0
    if charge <= lo:
        return 1.0
    upper = hi or lo * 2.0
    if charge >= upper:
        return 0.0
    return 1 - math.log(charge / lo) / math.log(upper / lo)


def score(game: dict, submissions: list[Submission]) -> float:
    """Conservative counterfactual: no credit for speculative fraud income."""
    rows = {item["position"]: item for item in game.get("items", [])}
    opponents = game.get("n_opp") or 1
    income = cost = 0.0
    for submission in submissions:
        item = rows.get(submission.position)
        if not item:
            continue
        income += opponents * submission.charge * _p_fair(item, submission.charge)
        for incoming in item.get("incoming", []):
            charge = incoming.get("a")
            if charge is None:
                continue
            if charge <= submission.limit:
                cost += charge
            elif incoming.get("verdict") == "fair":
                cost += 1.5 * charge
    return income - cost


def gate(values: list[float], items: int, baseline_scores: list[float]) -> Gate:
    if len(values) < MIN_EVAL_GAMES or items < MIN_EVAL_ITEMS:
        return Gate(False, len(values), items, 0.0, 0.0, 0.0, 0.0, "insufficient_history")
    array = np.asarray(values, dtype=float)
    mean = float(array.mean())
    se = float(array.std(ddof=1) / math.sqrt(len(array)))
    lower = mean - float(student_t.ppf(CONFIDENCE, len(array) - 1)) * se
    win_rate = float((array > 0).mean())
    scale = statistics.median(abs(value) for value in baseline_scores) if baseline_scores else 0
    drawdown_ok = float(array.min()) >= -(MAX_RELATIVE_DRAWDOWN * scale + 100)
    promoted = lower > 0 and win_rate >= MIN_WIN_RATE and drawdown_ok
    return Gate(
        promoted=promoted,
        games=len(values),
        items=items,
        mean_gain=round(mean, 2),
        lower_confidence_gain=round(lower, 2),
        win_rate=round(win_rate, 3),
        worst_gain=round(float(array.min()), 2),
        reason="promoted" if promoted else "no_reliable_gain",
    )


def evaluate(history: list[dict]) -> dict[str, Gate]:
    gains: dict[str, list[float]] = {}
    item_counts: dict[str, int] = {}
    baseline_scores: list[float] = []
    for index in range(MIN_TRAIN_GAMES, len(history)):
        train, game = history[:index], history[index]
        raw, items = _inputs(game)
        if not raw:
            continue
        baseline, alternatives = candidates(raw, items, _calibration(train), train)
        baseline_score = score(game, baseline)
        baseline_scores.append(baseline_score)
        for name, submissions in alternatives.items():
            gains.setdefault(name, []).append(score(game, submissions) - baseline_score)
            item_counts[name] = item_counts.get(name, 0) + len(raw)
    return {
        name: gate(gains.get(name, []), item_counts.get(name, 0), baseline_scores)
        for name in ("contextual", "robust_mc", "contextual_robust")
    }


def main() -> None:
    result = {name: asdict(value) for name, value in evaluate(load_history()).items()}
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
