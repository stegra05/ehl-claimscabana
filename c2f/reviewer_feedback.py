"""Adaptive feedback controller for wrongful rejection losses.

This module does not modify or replace :mod:`c2f.pricing`. It takes the production
submissions as an immutable baseline and returns a reviewer-only candidate. The mandatory
filter in :mod:`c2f.adaptive_filter` bounds that candidate before submission.
"""

from __future__ import annotations

import json
import statistics
from dataclasses import dataclass
from pathlib import Path

from c2f import calibrate
from c2f.models import Estimate, Submission
from c2f.paths import games_path

REJECT_BELOW = 2 / 3
MIN_CONSECUTIVE_SIGNALS = 2
TRADE_WINDOW = 2
MIN_TRADE_OBSERVATIONS = 3
SCOUT_UPLIFT = 1.03


@dataclass(frozen=True)
class Feedback:
    uplift: float
    penalty_cost: float
    wrong_accept_cost: float
    scout: bool  # the weak global probe allowed after a single rejection-dominated game
    reason: str


def loss_scale(game: dict) -> float:
    """Typical price of one decision in this game, used instead of a fixed EUR gate."""
    incoming = [
        float(charge.get("a") or 0.0)
        for item in game.get("items", [])
        for charge in item.get("incoming", [])
        if float(charge.get("a") or 0.0) > 0
    ]
    if incoming:
        return statistics.median(incoming)
    losses = [
        float(item.get("penalty_cost") or 0.0) + float(item.get("wrong_accept_cost") or 0.0)
        for item in game.get("items", [])
    ]
    return statistics.median([loss for loss in losses if loss > 0]) if any(losses) else 0.0


def rejection_signal(game: dict) -> tuple[float, float, bool]:
    penalty = sum(float(item.get("penalty_cost") or 0.0) for item in game["items"])
    wrong = sum(float(item.get("wrong_accept_cost") or 0.0) for item in game["items"])
    return penalty, wrong, penalty > wrong and penalty + wrong >= loss_scale(game)


def fit(history: list[dict]) -> Feedback:
    """Require repeated evidence, then size the response from the latest game only."""
    informative = [game for game in history if game.get("items")]
    if not informative:
        return Feedback(1.0, 0.0, 0.0, False, "no_history")
    latest = informative[-1]
    penalty, wrong, signal = rejection_signal(latest)
    # A tiny global probe is allowed after one material rejection-dominated game. Materiality
    # is the median incoming charge in that game, so it follows the case's own price scale.
    scout = signal
    if penalty + wrong < loss_scale(latest):
        return Feedback(1.0, penalty, wrong, scout, "loss_below_gate")
    if penalty <= wrong:
        return Feedback(1.0, penalty, wrong, scout, "fraud_risk_dominates")
    signals = 0
    for game in reversed(informative):
        _, _, game_signal = rejection_signal(game)
        if not game_signal:
            break
        signals += 1
    if signals < MIN_CONSECUTIVE_SIGNALS:
        return Feedback(1.0, penalty, wrong, scout, "awaiting_confirmation")
    # A bounded loss balance replaces the former fixed EUR denominator and 2.5x cap. It is in
    # [1, 2), and the final amount still scales per item in apply() and adaptive_filter.py.
    scale = loss_scale(latest)
    uplift = 1.0 + (penalty - wrong) / (penalty + wrong + scale)
    return Feedback(uplift, penalty, wrong, scout, "rejections_dominate")


def load_history(path: Path | None = None) -> list[dict]:
    source = path or games_path()
    if not source.exists():
        return []
    games = []
    for line in source.read_text().splitlines():
        try:
            game = json.loads(line)
        except json.JSONDecodeError:
            continue
        if game.get("items"):
            games.append(game)
    return sorted(games, key=lambda game: game["game_id"])


def signalling_trades(history: list[dict]) -> set[str]:
    """Trades whose own recent evidence is rejection-dominated, over the last games.

    Trades are the normalised buckets of :func:`c2f.calibrate.infer_trade`, so callers must
    normalise their side of the comparison too: a raw label the vocabulary does not know
    (``elektro``, ``trockenbau``, ``allgemein``) belongs to no bucket and earns no signal.
    """
    tallies: dict[str, list[float]] = {}  # trade -> [observations, penalty, wrong accept]
    for game in [game for game in history if game.get("items")][-TRADE_WINDOW:]:
        for item in game["items"]:
            trade = calibrate.infer_trade(item.get("description") or "", item.get("trade") or "")
            if not trade:
                continue
            tally = tallies.setdefault(trade, [0.0, 0.0, 0.0])
            tally[0] += 1
            tally[1] += float(item.get("penalty_cost") or 0.0)
            tally[2] += float(item.get("wrong_accept_cost") or 0.0)
    return {
        trade
        for trade, (observations, penalty, wrong) in tallies.items()
        if observations >= MIN_TRADE_OBSERVATIONS and penalty > wrong
    }


def apply(
    baseline: list[Submission], estimates: list[Estimate], history: list[dict]
) -> list[Submission]:
    """Return a reviewer-only candidate; charges and zero limits never change."""
    feedback = fit(history)
    signalling = signalling_trades(history) if feedback.uplift > 1 else set()
    estimates_by_position = {estimate.position: estimate for estimate in estimates}
    out = []
    for submission in baseline:
        estimate = estimates_by_position.get(submission.position)
        if (
            estimate is None
            or submission.limit <= 0
            or estimate.p_covered <= REJECT_BELOW
        ):
            out.append(submission)
            continue
        # Fade the response to zero as coverage approaches the rejection threshold.
        coverage_weight = min(
            1.0,
            max(0.0, (estimate.p_covered - REJECT_BELOW) / (1.0 - REJECT_BELOW)),
        )
        if calibrate.infer_trade("", estimate.trade) in signalling:
            uplift = feedback.uplift
        elif feedback.scout:
            uplift = SCOUT_UPLIFT
        else:
            out.append(submission)
            continue
        limit = submission.limit * uplift**coverage_weight
        out.append(submission.model_copy(update={"limit": round(limit, 2)}))
    return out
