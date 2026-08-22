"""History-only corrections for correlated LLM valuation errors.

The LLM estimate remains the prior. Reviewed games contribute interval-derived log residuals
and widen its uncertainty with an empirical conformal radius. Context buckets are deliberately
small and interpretable: item kind, value scale and a high-value description flag. Sparse
contexts shrink to their kind and then to the global history.
"""

from __future__ import annotations

import math
import re
import statistics
from dataclasses import dataclass

import numpy as np

from c2f import calibrate
from c2f.models import Estimate, LineItem

MIN_CONTEXT = 5
PRIOR_STRENGTH = 5.0
MAX_SHIFT = 0.8
CONFORMAL_QUANTILE = 0.8
HIGH_VALUE = re.compile(
    r"\b(luxury|expensive|designer|antique|artwork|painting|restoration|watch|jewel|"
    r"valuable|wertvoll|luxus|gem[aä]lde|kunstwerk|restaurierung|uhr|schmuck)\b",
    re.I,
)


def scale_bucket(median: float) -> str:
    if median < 250:
        return "small"
    if median < 1500:
        return "medium"
    return "large"


def context_key(kind: str, median: float, description: str) -> str:
    special = "valuable" if HIGH_VALUE.search(description) else "ordinary"
    return f"{kind or 'service'}:{scale_bucket(median)}:{special}"


@dataclass(frozen=True)
class Adjustment:
    estimate: Estimate
    context: str
    shift: float
    conformal_radius: float
    ood_score: float
    observations: int


class RiskModel:
    def __init__(self, samples: dict[str, list[float]], log_medians: dict[str, list[float]]):
        self.samples = samples
        self.log_medians = log_medians

    @classmethod
    def fit(cls, games: list[dict]) -> RiskModel:
        samples: dict[str, list[float]] = {}
        log_medians: dict[str, list[float]] = {}
        for game in games:
            for item in game.get("items", []):
                median = item.get("median") or 0.0
                if median <= 0 or item.get("stated_value"):
                    continue
                residual = calibrate.residual(item)
                if residual is None or not math.isfinite(residual):
                    continue
                kind = item.get("kind") or "service"
                description = item.get("description") or ""
                keys = ("global", f"kind:{kind}", context_key(kind, median, description))
                for key in keys:
                    samples.setdefault(key, []).append(float(residual))
                    log_medians.setdefault(key, []).append(math.log(median))
        return cls(samples, log_medians)

    def _group(self, est: Estimate, description: str) -> tuple[str, list[float]]:
        context = context_key(est.kind, est.median, description)
        for key in (context, f"kind:{est.kind or 'service'}", "global"):
            values = self.samples.get(key, [])
            if len(values) >= MIN_CONTEXT or key == "global":
                return key, values
        return "global", []

    def adjust(self, est: Estimate, item: LineItem) -> Adjustment:
        if est.stated_value or est.median <= 0:
            return Adjustment(est, "stated", 0.0, 0.0, 0.0, 0)
        key, values = self._group(est, item.description)
        if not values:
            return Adjustment(est, key, 0.0, 0.0, 1.0, 0)

        global_values = self.samples.get("global", values)
        parent = self.samples.get(f"kind:{est.kind or 'service'}", global_values)
        parent_shift = statistics.median(parent)
        local_shift = statistics.median(values)
        weight = len(values) / (len(values) + PRIOR_STRENGTH)
        shift = float(
            np.clip(
                weight * local_shift + (1 - weight) * parent_shift,
                -MAX_SHIFT,
                MAX_SHIFT,
            )
        )
        errors = np.abs(np.asarray(values) - shift)
        radius = float(np.quantile(errors, CONFORMAL_QUANTILE, method="higher"))

        historical = self.log_medians.get(key, [])
        ood = 1.0
        if historical:
            centre = statistics.median(historical)
            mad = statistics.median(abs(x - centre) for x in historical)
            robust_z = abs(math.log(est.median) - centre) / max(1.4826 * mad, 0.35)
            sparsity = MIN_CONTEXT / (MIN_CONTEXT + len(values))
            ood = float(np.clip(max(sparsity, robust_z / 4), 0, 1))

        # OOD never guesses a direction. It only makes the posterior humbler.
        sigma = max(est.sigma, radius / 1.2816, est.sigma * (1 + 0.5 * ood))
        adjusted = est.model_copy(
            update={
                "median": round(est.median * math.exp(shift), 2),
                "sigma": min(sigma, 1.0),
            }
        )
        return Adjustment(adjusted, key, shift, radius, ood, len(values))
