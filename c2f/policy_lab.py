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

from c2f import calibrate, fraud_shock, monte_carlo, pricing, reviewer_feedback
from c2f.models import Estimate, LineItem, Submission
from c2f.risk import RiskModel

LIVE_GAMES = Path("out/games.jsonl")
REVIEWED_GAMES = Path("data/games.jsonl")
MIN_TRAIN_GAMES = 3
MIN_EVAL_GAMES = 4
MIN_EVAL_ITEMS = 20
MIN_WIN_RATE = 0.6
MIN_ACTIVATIONS = 4
CONFIDENCE = 0.8
MAX_RELATIVE_DRAWDOWN = 0.25
MAX_CHARGE_UPLIFT = 0.10
MIN_CHARGE_RATIO = 0.70
MAX_LIMIT_UPLIFT = 0.0
MIN_LIMIT_RATIO = 0.80


@dataclass(frozen=True)
class Gate:
    promoted: bool
    games: int
    items: int
    activations: int
    mean_gain: float
    lower_confidence_gain: float
    win_rate: float
    activation_win_rate: float
    worst_gain: float
    reason: str


def load_history(path: Path | None = None) -> list[dict]:
    if path is None:
        path = LIVE_GAMES if LIVE_GAMES.exists() else REVIEWED_GAMES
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
    kind_groups: dict[str, list[float]] = {}
    trade_groups: dict[str, list[float]] = {}
    unit_groups: dict[tuple[str, str], list[float]] = {}
    for game in games:
        for item in game.get("items", []):
            residual = calibrate.residual(item)
            if residual is not None:
                kind = item.get("kind") or "service"
                kind_groups.setdefault(kind, []).append(residual)
                trade = calibrate.infer_trade(
                    item.get("description") or "", item.get("trade") or ""
                )
                if trade:
                    trade_groups.setdefault(trade, []).append(residual)
                    key = (trade, calibrate.unit_class(item.get("unit") or ""))
                    unit_groups.setdefault(key, []).append(residual)
    shifts = {
        kind: float(np.clip(statistics.median(values), -calibrate.MAX_SHIFT, calibrate.MAX_SHIFT))
        for kind, values in kind_groups.items()
        if len(values) >= calibrate.MIN_ITEMS
    }
    trade_shifts = {}
    for trade, values in trade_groups.items():
        if len(values) >= calibrate.MIN_TRADE_ITEMS:
            base_kind = "goods" if trade in ("elektronik", "wertsachen_kunst") else "service"
            trade_shifts[trade] = calibrate.shrink(values, shifts.get(base_kind, 0.0))
    unit_shifts = {
        key: calibrate.shrink(values, trade_shifts[key[0]])
        for key, values in unit_groups.items()
        if len(values) >= calibrate.MIN_TRADE_ITEMS and key[0] in trade_shifts
    }
    centred = [
        value - shifts.get(kind, 0.0) for kind, values in kind_groups.items() for value in values
    ]
    spread = (
        math.sqrt(sum(value * value for value in centred) / len(centred))
        if centred
        else pricing.DEFAULT_SPREAD
    )
    return calibrate.Calibration(shifts, trade_shifts, unit_shifts, spread)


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
                trade=row.get("trade") or "",
                reasoning=row.get("reasoning") or "",
            )
        )
        items.append(
            LineItem(
                position=row["position"],
                description=row.get("description") or "",
                quantity=row.get("quantity") or 1,
                unit=row.get("unit") or "",
            )
        )
    return estimates, items


def candidates(
    raw: list[Estimate], items: list[LineItem], cal: calibrate.Calibration, history: list[dict]
) -> tuple[list[Submission], dict[str, list[Submission]]]:
    by_item = {item.position: item for item in items}
    baseline_estimates = [cal.apply(estimate, by_item[estimate.position]) for estimate in raw]
    baseline = pricing.decide(baseline_estimates, cal.spread)
    risk = RiskModel.fit(history, cal)
    contextual = [
        risk.adjust(estimate, by_item[estimate.position]).estimate
        for estimate in baseline_estimates
    ]
    raw_alternatives = {
        "contextual": pricing.decide(contextual, cal.spread),
        "robust_mc": monte_carlo.decide_robust(baseline_estimates, spread=cal.spread),
        "contextual_robust": monte_carlo.decide_robust(contextual, spread=cal.spread),
    }
    alternatives = {
        name: safety_envelope(baseline, submissions)
        for name, submissions in raw_alternatives.items()
    }
    alternatives["adaptive_review"] = reviewer_feedback.apply(baseline, baseline_estimates, history)
    alternatives["fraud_shock"] = fraud_shock.apply(baseline, history)
    return baseline, alternatives


def safety_envelope(baseline: list[Submission], candidate: list[Submission]) -> list[Submission]:
    """Bound a research policy around the production policy before scoring it.

    A model with little history cannot create exposure where production chose zero, raise a
    reviewer limit, or aggressively reprice an item. The gate still decides whether the
    bounded candidate has earned promotion.
    """
    candidate_by_position = {submission.position: submission for submission in candidate}
    out = []
    for base in baseline:
        proposed = candidate_by_position.get(base.position, base)
        if base.charge > 0:
            charge = float(
                np.clip(
                    proposed.charge,
                    base.charge * MIN_CHARGE_RATIO,
                    base.charge * (1 + MAX_CHARGE_UPLIFT),
                )
            )
        else:
            charge = 0.0
        if base.limit > 0:
            limit = float(
                np.clip(
                    proposed.limit,
                    base.limit * MIN_LIMIT_RATIO,
                    base.limit * (1 + MAX_LIMIT_UPLIFT),
                )
            )
        else:
            limit = 0.0
        out.append(
            Submission(position=base.position, charge=round(charge, 2), limit=round(limit, 2))
        )
    return out


def _p_fair(item: dict, charge: float) -> float:
    """Lower-bound probability used by the promotion gate.

    The leaderboard identifies an interval for t, not a distribution inside that interval.
    A charge no greater than t_lo is proven fair. Anything above it receives no issuer credit;
    interpolating toward t_hi made aggressive prices look better without evidence.
    """
    lo = item.get("t_lo") or 0.0
    return float(0 < charge <= lo)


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


def gate(
    values: list[float],
    items: int,
    baseline_scores: list[float],
    active: list[bool] | None = None,
) -> Gate:
    active_flags = active or [True] * len(values)
    active_values = [value for value, changed in zip(values, active_flags, strict=True) if changed]
    if len(values) < MIN_EVAL_GAMES or items < MIN_EVAL_ITEMS:
        return Gate(
            False,
            len(values),
            items,
            len(active_values),
            0.0,
            0.0,
            0.0,
            0.0,
            0.0,
            "insufficient_history",
        )
    array = np.asarray(values, dtype=float)
    mean = float(array.mean())
    se = float(array.std(ddof=1) / math.sqrt(len(array)))
    lower = mean - float(student_t.ppf(CONFIDENCE, len(array) - 1)) * se
    win_rate = float((array > 0).mean())
    activation_win_rate = (
        float((np.asarray(active_values, dtype=float) > 0).mean()) if active_values else 0.0
    )
    scale = statistics.median(abs(value) for value in baseline_scores) if baseline_scores else 0
    drawdown_ok = float(array.min()) >= -(MAX_RELATIVE_DRAWDOWN * scale + 100)
    enough_activations = len(active_values) >= MIN_ACTIVATIONS
    promoted = (
        lower > 0 and activation_win_rate >= MIN_WIN_RATE and drawdown_ok and enough_activations
    )
    reason = "promoted" if promoted else "no_reliable_gain"
    if not enough_activations:
        reason = "insufficient_activations"
    return Gate(
        promoted=promoted,
        games=len(values),
        items=items,
        activations=len(active_values),
        mean_gain=round(mean, 2),
        lower_confidence_gain=round(lower, 2),
        win_rate=round(win_rate, 3),
        activation_win_rate=round(activation_win_rate, 3),
        worst_gain=round(float(array.min()), 2),
        reason=reason,
    )


def evaluate(history: list[dict]) -> dict[str, Gate]:
    gains: dict[str, list[float]] = {}
    active: dict[str, list[bool]] = {}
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
            active.setdefault(name, []).append(submissions != baseline)
            item_counts[name] = item_counts.get(name, 0) + len(raw)
    return {
        name: gate(
            gains.get(name, []),
            item_counts.get(name, 0),
            baseline_scores,
            active.get(name, []),
        )
        for name in (
            "contextual",
            "robust_mc",
            "contextual_robust",
            "adaptive_review",
            "fraud_shock",
        )
    }


def main() -> None:
    result = {name: asdict(value) for name, value in evaluate(load_history()).items()}
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
