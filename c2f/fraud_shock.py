"""One-round reviewer exposure brake after a measured fraud shock.

This optional post-processor never changes issuer charges. It keeps a steady upper exposure
envelope, tightens it for one round after a measured fraud shock, and then automatically
releases to the steady envelope unless the shock repeats.
"""

from __future__ import annotations

from dataclasses import dataclass

from c2f.models import Submission

MIN_WRONG_ACCEPT_COST = 3000.0
MIN_FRAUD_TO_PENALTY_RATIO = 5.0
PENALTY_FLOOR = 100.0
BASE_ACCEPTANCE_LIMIT = 5000.0
SHOCK_ACCEPTANCE_LIMIT = 3000.0


@dataclass(frozen=True)
class Shock:
    active: bool
    acceptance_limit: float
    penalty_cost: float
    wrong_accept_cost: float
    fraud_to_penalty_ratio: float
    reason: str


@dataclass(frozen=True)
class Counterfactual:
    prevented_wrong_accept_cost: float
    added_rejection_penalty: float
    net_gain: float


def fit(history: list[dict]) -> Shock:
    """Activate for one round only after a large, fraud-dominated reviewer loss."""
    informative = [game for game in history if game.get("items")]
    if not informative:
        return Shock(False, BASE_ACCEPTANCE_LIMIT, 0.0, 0.0, 0.0, "no_history")

    latest = informative[-1]
    penalty = sum(float(item.get("penalty_cost") or 0.0) for item in latest["items"])
    wrong = sum(float(item.get("wrong_accept_cost") or 0.0) for item in latest["items"])
    ratio = wrong / max(penalty, PENALTY_FLOOR)
    if wrong < MIN_WRONG_ACCEPT_COST:
        reason = "wrong_accept_below_gate"
    elif ratio < MIN_FRAUD_TO_PENALTY_RATIO:
        reason = "fraud_not_dominant"
    else:
        reason = "fraud_shock"
    active = reason == "fraud_shock"
    limit = SHOCK_ACCEPTANCE_LIMIT if active else BASE_ACCEPTANCE_LIMIT
    return Shock(active, limit, penalty, wrong, ratio, reason)


def apply(baseline: list[Submission], history: list[dict]) -> list[Submission]:
    """Apply a steady exposure envelope, tightened for one round after a shock."""
    limit = fit(history).acceptance_limit
    return [
        submission.model_copy(update={"limit": round(min(submission.limit, limit), 2)})
        for submission in baseline
    ]


def counterfactual(game: dict, cap: float = BASE_ACCEPTANCE_LIMIT) -> Counterfactual:
    """Score a cap from settled transactions without guessing the hidden threshold."""
    prevented = penalty = 0.0
    for item in game.get("items", []):
        for incoming in item.get("incoming", []):
            charge = incoming.get("a")
            if charge is None or not incoming.get("accepted") or charge <= cap:
                continue
            if incoming.get("verdict") == "fraud":
                prevented += float(charge)
            elif incoming.get("verdict") == "fair":
                penalty += 0.5 * float(charge)
    return Counterfactual(
        prevented_wrong_accept_cost=round(prevented, 2),
        added_rejection_penalty=round(penalty, 2),
        net_gain=round(prevented - penalty, 2),
    )
