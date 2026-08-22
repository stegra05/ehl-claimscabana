"""Opt-in mathematical post-processors around the unchanged production policy."""

from __future__ import annotations

import os

from c2f import fraud_shock, reviewer_feedback
from c2f.models import Estimate, Submission

ENV = "C2F_PLUGINS"
ADAPTIVE_REVIEW = "adaptive-review"
FRAUD_SHOCK = "fraud-shock-brake"


def enabled() -> set[str]:
    return {name.strip().lower() for name in os.getenv(ENV, "").split(",") if name.strip()}


def apply(baseline: list[Submission], estimates: list[Estimate]) -> tuple[list[Submission], dict]:
    names = enabled()
    known = {ADAPTIVE_REVIEW, FRAUD_SHOCK}
    unknown = names - known
    report: dict = {"enabled": [], "unknown": sorted(unknown), "changed": False}
    candidate = baseline
    history = None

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
                "scout_active": reviewer_feedback.scout_signal(history),
                "reason": feedback.reason,
            }
        except Exception as error:
            # An optional post-processor must never interrupt the working submission path.
            report["error"] = type(error).__name__

    if FRAUD_SHOCK in names:
        report["enabled"].append(FRAUD_SHOCK)
        before_brake = candidate
        try:
            if history is None:
                history = reviewer_feedback.load_history()
            shock = fraud_shock.fit(history)
            candidate = fraud_shock.apply(candidate, history)
            report["fraud_shock"] = {
                "active": shock.active,
                "cap": shock.acceptance_limit,
                "penalty_cost": round(shock.penalty_cost, 2),
                "wrong_accept_cost": round(shock.wrong_accept_cost, 2),
                "fraud_to_penalty_ratio": round(shock.fraud_to_penalty_ratio, 3),
                "reason": shock.reason,
            }
        except Exception as error:
            candidate = before_brake
            report["error"] = type(error).__name__

    changed = candidate != baseline
    changes = [
        {
            "position": before.position,
            "limit_before": before.limit,
            "limit_after": after.limit,
        }
        for before, after in zip(baseline, candidate, strict=True)
        if before.limit != after.limit
    ]
    report["changed"] = changed
    report["changes"] = changes
    return candidate, report
