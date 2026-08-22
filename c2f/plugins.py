"""Opt-in mathematical post-processors around the unchanged production policy."""

from __future__ import annotations

import os

from c2f import reviewer_feedback
from c2f.models import Estimate, Submission

ENV = "C2F_PLUGINS"
ADAPTIVE_REVIEW = "adaptive-review"


def enabled() -> set[str]:
    return {name.strip().lower() for name in os.getenv(ENV, "").split(",") if name.strip()}


def apply(baseline: list[Submission], estimates: list[Estimate]) -> tuple[list[Submission], dict]:
    names = enabled()
    unknown = names - {ADAPTIVE_REVIEW}
    if ADAPTIVE_REVIEW not in names:
        return baseline, {
            "enabled": [],
            "unknown": sorted(unknown),
            "changed": False,
        }

    try:
        history = reviewer_feedback.load_history()
        feedback = reviewer_feedback.fit(history)
        candidate = reviewer_feedback.apply(baseline, estimates, history)
    except Exception as error:
        # An optional post-processor must never interrupt the working submission path.
        return baseline, {
            "enabled": [ADAPTIVE_REVIEW],
            "unknown": sorted(unknown),
            "changed": False,
            "error": type(error).__name__,
        }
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
    return candidate, {
        "enabled": [ADAPTIVE_REVIEW],
        "unknown": sorted(unknown),
        "changed": changed,
        "changes": changes,
        "adaptive_review": {
            "uplift": round(feedback.uplift, 3),
            "penalty_cost": round(feedback.penalty_cost, 2),
            "wrong_accept_cost": round(feedback.wrong_accept_cost, 2),
            "reason": feedback.reason,
        },
    }
