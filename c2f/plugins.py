"""Opt-in mathematical post-processors around the unchanged production policy."""

from __future__ import annotations

import os

from c2f import pricing, reviewer_feedback
from c2f.models import Estimate, Submission

ENV = "C2F_PLUGINS"
ADAPTIVE_REVIEW = "adaptive-review"
KNOWN = {ADAPTIVE_REVIEW}


def enabled() -> set[str]:
    return {name.strip().lower() for name in os.getenv(ENV, "").split(",") if name.strip()}


def apply(baseline: list[Submission], estimates: list[Estimate]) -> tuple[list[Submission], dict]:
    names = enabled()
    report: dict = {"enabled": [], "unknown": sorted(names - KNOWN), "errors": {}, "changed": False}
    candidate = baseline

    if ADAPTIVE_REVIEW in names:
        report["enabled"].append(ADAPTIVE_REVIEW)
        try:
            history = reviewer_feedback.load_history()
            feedback = reviewer_feedback.fit(history)
            candidate = reviewer_feedback.apply(candidate, estimates, history)
            report["adaptive_review"] = {
                "uplift": round(feedback.uplift, 3),
                "penalty_cost": round(feedback.penalty_cost, 2),
                "wrong_accept_cost": round(feedback.wrong_accept_cost, 2),
                "scout_active": feedback.scout,
                "reason": feedback.reason,
            }
        except Exception as error:
            # An optional post-processor must never interrupt the working submission path.
            # The branch assigns `candidate` in one step, so a failure leaves it as it was.
            report["errors"][ADAPTIVE_REVIEW] = type(error).__name__

    # Plugins may adjust b, but the production tail invariant is final and non-optional.
    candidate = pricing.guard_limits(candidate, estimates)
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
