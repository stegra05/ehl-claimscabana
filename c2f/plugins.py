"""Mandatory mathematical post-processors around the unchanged production policy."""

from __future__ import annotations

from c2f import adaptive_filter, pricing, reviewer_feedback
from c2f.models import Estimate, Submission

ADAPTIVE_REVIEW = "adaptive-review"
ADAPTIVE_FILTER = "adaptive-filter"
REQUIRED = [ADAPTIVE_REVIEW, ADAPTIVE_FILTER]


def apply(
    baseline: list[Submission],
    estimates: list[Estimate],
    history: list[dict] | None = None,
) -> tuple[list[Submission], dict]:
    report: dict = {"enabled": REQUIRED.copy(), "errors": {}, "changed": False}
    candidate = baseline
    history_data = history

    try:
        if history_data is None:
            history_data = reviewer_feedback.load_history()
        feedback = reviewer_feedback.fit(history_data)
        candidate = reviewer_feedback.apply(candidate, estimates, history_data)
        report["adaptive_review"] = {
            "uplift": round(feedback.uplift, 3),
            "penalty_cost": round(feedback.penalty_cost, 2),
            "wrong_accept_cost": round(feedback.wrong_accept_cost, 2),
            "scout_active": feedback.scout,
            "reason": feedback.reason,
        }
    except Exception as error:
        # A controller failure leaves the production baseline untouched.
        report["errors"][ADAPTIVE_REVIEW] = type(error).__name__

    try:
        candidate = adaptive_filter.apply(baseline, candidate, estimates, history_data or [])
    except Exception as error:
        # The simple production circuit breaker remains the fail-closed fallback.
        report["errors"][ADAPTIVE_FILTER] = type(error).__name__
        candidate = pricing.guard_limits(baseline, estimates)

    report["changed"] = candidate != baseline
    report["changes"] = [
        {
            "position": before.position,
            "limit_before": before.limit,
            "limit_after": after.limit,
        }
        for before, after in zip(baseline, candidate, strict=True)
        if before.limit != after.limit
    ]
    return candidate, report
