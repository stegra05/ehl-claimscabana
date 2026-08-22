"""Optional feedback controller for wrongful rejection losses.

This module does not modify or replace :mod:`c2f.pricing`. It takes the production
submissions as an immutable baseline and returns an alternative candidate for offline replay.
Only the promotion gate in :mod:`c2f.policy_lab` decides whether the candidate is reliable.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

from c2f import calibrate
from c2f.models import Estimate, Submission

MIN_REVIEW_LOSS = 500.0
WRONG_ACCEPT_FLOOR = 100.0
MAX_LIMIT_UPLIFT = 2.5
MIN_BASE_LIMIT = 200.0
MAX_BASE_LIMIT = 500.0
MAX_LIMIT_INCREMENT = 500.0
REJECT_BELOW = 2 / 3
MIN_CONSECUTIVE_SIGNALS = 2
TRADE_WINDOW = 2
MIN_TRADE_OBSERVATIONS = 3
SCOUT_MIN_REVIEW_LOSS = 500.0
SCOUT_MIN_PENALTY_RATIO = 1.2
SCOUT_UPLIFT = 1.03
SCOUT_MAX_INCREMENT = 50.0
LIVE_HISTORY = Path("out/games.jsonl")
REVIEWED_HISTORY = Path("data/games.jsonl")


@dataclass(frozen=True)
class Feedback:
    uplift: float
    penalty_cost: float
    wrong_accept_cost: float
    scout: bool  # the weak global probe allowed after a single rejection-dominated game
    reason: str


def fit(history: list[dict]) -> Feedback:
    """Require repeated evidence, then size the response from the latest game only."""
    informative = [game for game in history if game.get("items")]
    if not informative:
        return Feedback(1.0, 0.0, 0.0, False, "no_history")
    latest = informative[-1]
    penalty = sum(float(item.get("penalty_cost") or 0.0) for item in latest["items"])
    wrong = sum(float(item.get("wrong_accept_cost") or 0.0) for item in latest["items"])
    # A tiny global probe is allowed after one clearly rejection-dominated game. Its gates are
    # strictly weaker than the full response below, so it never fires when fraud dominates.
    scout = (
        penalty + wrong >= SCOUT_MIN_REVIEW_LOSS
        and penalty / max(wrong, WRONG_ACCEPT_FLOOR) >= SCOUT_MIN_PENALTY_RATIO
    )
    if penalty + wrong < MIN_REVIEW_LOSS:
        return Feedback(1.0, penalty, wrong, scout, "loss_below_gate")
    if penalty <= wrong:
        return Feedback(1.0, penalty, wrong, scout, "fraud_risk_dominates")
    signals = 0
    for game in reversed(informative):
        game_penalty = sum(float(item.get("penalty_cost") or 0.0) for item in game["items"])
        game_wrong = sum(float(item.get("wrong_accept_cost") or 0.0) for item in game["items"])
        if game_penalty + game_wrong < MIN_REVIEW_LOSS or game_penalty <= game_wrong:
            break
        signals += 1
    if signals < MIN_CONSECUTIVE_SIGNALS:
        return Feedback(1.0, penalty, wrong, scout, "awaiting_confirmation")
    # The square root responds to a severe imbalance without copying a noisy loss ratio.
    uplift = min(MAX_LIMIT_UPLIFT, math.sqrt(penalty / max(wrong, WRONG_ACCEPT_FLOOR)))
    return Feedback(uplift, penalty, wrong, scout, "rejections_dominate")


def load_history(path: Path | None = None) -> list[dict]:
    source = path or (LIVE_HISTORY if LIVE_HISTORY.exists() else REVIEWED_HISTORY)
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
        if observations >= MIN_TRADE_OBSERVATIONS
        and penalty + wrong >= MIN_REVIEW_LOSS
        and penalty > wrong
    }


def apply(
    baseline: list[Submission], estimates: list[Estimate], history: list[dict]
) -> list[Submission]:
    """Return a bounded reviewer-only candidate; charges and zero limits never change."""
    feedback = fit(history)
    signalling = signalling_trades(history) if feedback.uplift > 1 else set()
    estimates_by_position = {estimate.position: estimate for estimate in estimates}
    out = []
    for submission in baseline:
        estimate = estimates_by_position.get(submission.position)
        if (
            estimate is None
            or submission.limit < MIN_BASE_LIMIT
            or submission.limit > MAX_BASE_LIMIT
            or estimate.p_covered <= REJECT_BELOW
        ):
            out.append(submission)
            continue
        # Fade the response to zero as coverage approaches the rejection threshold.
        coverage_weight = min(1.0, max(0.0, 3 * estimate.p_covered - 2))
        if calibrate.infer_trade("", estimate.trade) in signalling:
            uplift = feedback.uplift
            max_increment = MAX_LIMIT_INCREMENT
        elif feedback.scout:
            uplift = SCOUT_UPLIFT
            max_increment = SCOUT_MAX_INCREMENT
        else:
            out.append(submission)
            continue
        limit = min(
            submission.limit * uplift**coverage_weight,
            submission.limit + max_increment,
        )
        out.append(submission.model_copy(update={"limit": round(limit, 2)}))
    return out
