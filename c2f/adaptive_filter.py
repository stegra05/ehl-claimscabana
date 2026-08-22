"""Mandatory final safety boundary for submission post-processors.

The production policy remains the baseline. Post-processors may propose a different reviewer
limit, but this module is the last step before submission and decides how far that proposal may
move for each item.

Two constants are intentionally not learned:

* ``REJECT_BELOW`` comes from the payoff table.
* ``MAX_UNSTATED_LIMIT`` is the safe starting circuit breaker for an unstated value.

Repeated fair evidence may relax that starting limit. Everything else adapts to the item's
calibrated median and coverage confidence.
"""

from __future__ import annotations

import math

from scipy.stats import norm

from c2f import calibrate, pricing
from c2f.models import Estimate, Submission

# The optimal reviewer threshold requires a 2/3 fair probability. A post-processor may correct
# a conservative baseline, but it may not enter the opposite tail where even a 1/3 fair chance
# is no longer supported by our own belief. Both numbers come from the same 1:2 payoff ratio.
MIN_TAIL_SURVIVAL = 1.0 - pricing.REJECT_BELOW
MIN_PROFILE_GAMES = 2


def _review_cost(limit: float, observations: list[tuple[float, float, str]]) -> float:
    total = 0.0
    for median, charge, verdict in observations:
        if charge <= limit * median:
            total += charge
        elif verdict == "fair":
            total += 1.5 * charge
    return total


def _trade_observations(
    estimate: Estimate, history: list[dict]
) -> dict[int, list[tuple[float, float, str]]]:
    trade = calibrate.infer_trade("", estimate.trade)
    by_game: dict[int, list[tuple[float, float, str]]] = {}
    for game in history:
        for item in game.get("items", []):
            item_trade = calibrate.infer_trade(
                item.get("description") or "", item.get("trade") or ""
            )
            median = float(item.get("median") or 0.0)
            if not trade or item_trade != trade or median <= 0:
                continue
            for incoming in item.get("incoming", []):
                charge = float(incoming.get("a") or 0.0)
                verdict = incoming.get("verdict")
                if charge > 0 and verdict in {"fair", "fraud"}:
                    by_game.setdefault(int(game.get("game_id") or 0), []).append(
                        (median, charge, verdict)
                    )
    return by_game


def learned_outer_ceiling(estimate: Estimate, history: list[dict]) -> float:
    """Raise the fallback ceiling only when repeated same-trade outcomes support it.

    Candidate ratios are settled against the exact incoming charges and verdicts in prior
    games. The learned ceiling may not extrapolate above the largest fair charge observed in
    that trade. Sparse, unknown, or fraud-heavy buckets retain the EUR 3,000 circuit breaker.
    """
    by_game = _trade_observations(estimate, history)
    observations = [observation for game in by_game.values() for observation in game]
    max_fair = 0.0
    for _, charge, verdict in observations:
        if verdict == "fair":
            max_fair = max(max_fair, charge)

    fallback = pricing.MAX_UNSTATED_LIMIT
    if len(by_game) < MIN_PROFILE_GAMES or max_fair <= fallback:
        return fallback

    ratios = sorted({0.0, *(charge / median for median, charge, _ in observations)})
    best_ratio = min(ratios, key=lambda ratio: (_review_cost(ratio, observations), ratio))
    fallback_cost = sum(
        charge if charge <= fallback else 1.5 * charge
        for _, charge, verdict in observations
        if charge <= fallback or verdict == "fair"
    )
    if _review_cost(best_ratio, observations) >= fallback_cost:
        return fallback
    return round(max(fallback, min(best_ratio * estimate.median, max_fair)), 2)


def supported_uplift(
    baseline: Submission,
    candidate: Submission,
    estimate: Estimate,
    history: list[dict],
) -> bool:
    """Require an uplift to be non-worse in absolute and value-relative historical replay."""
    if candidate.limit <= baseline.limit:
        return True
    by_game = _trade_observations(estimate, history)
    if len(by_game) < MIN_PROFILE_GAMES or estimate.median <= 0:
        return False

    baseline_ratio = baseline.limit / estimate.median
    candidate_ratio = candidate.limit / estimate.median
    return all(
        _review_cost(candidate_ratio, observations)
        <= _review_cost(baseline_ratio, observations)
        and _absolute_review_cost(candidate.limit, observations)
        <= _absolute_review_cost(baseline.limit, observations)
        for observations in by_game.values()
    )


def _absolute_review_cost(
    limit: float, observations: list[tuple[float, float, str]]
) -> float:
    total = 0.0
    for _, charge, verdict in observations:
        if charge <= limit:
            total += charge
        elif verdict == "fair":
            total += 1.5 * charge
    return total


def ceiling(
    baseline: Submission, estimate: Estimate | None, history: list[dict] | None = None
) -> float:
    """Return the item-specific maximum reviewer limit a plugin may propose.

    The baseline is never tightened here unless a hard invariant requires it. This keeps the
    production policy unchanged while bounding only the extra exposure introduced by plugins.
    """
    if estimate is None or not math.isfinite(estimate.p_covered):
        return 0.0
    p_covered = min(1.0, max(0.0, estimate.p_covered))
    if (
        not math.isfinite(estimate.median)
        or estimate.median <= 0
        or p_covered <= pricing.REJECT_BELOW
    ):
        return 0.0
    if (
        estimate.stated_value
        and estimate.stated_value > 0
        and math.isfinite(estimate.stated_value)
    ):
        return round(estimate.stated_value * (1 + pricing.STATED_LIMIT_MARGIN), 2)

    conditional_survival = MIN_TAIL_SURVIVAL / p_covered
    model_ceiling = estimate.median * math.exp(
        -pricing.SPREAD_CAP * norm.ppf(conditional_survival)
    )
    # A plugin guard must not silently rewrite the already reviewed production policy. The
    # absolute circuit breaker is the exception and remains final for every unstated item.
    return round(
        min(
            learned_outer_ceiling(estimate, history or []),
            max(baseline.limit, model_ceiling),
        ),
        2,
    )


def apply(
    baseline: list[Submission],
    candidate: list[Submission],
    estimates: list[Estimate],
    history: list[dict] | None = None,
) -> list[Submission]:
    """Apply mandatory invariants and return exactly the baseline set of positions.

    Plugins are reviewer-only. A missing, duplicate or unexpected candidate cannot alter a
    charge, create an item, or remove an item from the final submission.
    """
    candidate_positions = [submission.position for submission in candidate]
    if len(candidate_positions) != len(set(candidate_positions)):
        candidate = baseline

    proposed = {submission.position: submission for submission in candidate}
    by_position = {estimate.position: estimate for estimate in estimates}
    out = []
    for original in baseline:
        changed = proposed.get(original.position, original)
        estimate = by_position.get(original.position)
        if estimate and not supported_uplift(original, changed, estimate, history or []):
            changed = original
        proposed_limit = changed.limit if math.isfinite(changed.limit) else original.limit
        safe_limit = min(
            proposed_limit,
            ceiling(original, estimate, history),
        )
        out.append(original.model_copy(update={"limit": round(max(0.0, safe_limit), 2)}))
    return out
