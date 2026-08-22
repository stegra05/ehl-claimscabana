"""Optional pricing policies built on top of the existing posterior over ``t``.

The default live behaviour remains in :mod:`c2f.pricing`.  This module only adds an
opt-in fairness policy that constrains the existing price instead of changing the
estimator, calibration, or opponent model.
"""

import math
from dataclasses import dataclass

from scipy.stats import norm

from c2f.models import Estimate, Opponents, Submission
from c2f.pricing import LIMIT_MIN_P_COVERED, charge, limit


def _floor_cents(value: float) -> float:
    """Round a charge down so cent rounding cannot break its fairness bound."""
    return math.floor(value * 100 + 1e-9) / 100


def _ceil_cents(value: float) -> float:
    """Round a limit up so cent rounding cannot break its fairness bound."""
    return math.ceil(value * 100 - 1e-9) / 100


@dataclass(frozen=True)
class AdaptiveFairPolicy:
    """Constrain prices using the uncertainty already estimated by the pipeline.

    ``max_charge_fraud_risk`` bounds ``P(a > t)`` under the zero-inflated
    lognormal posterior.  ``max_fair_rejection_risk`` bounds ``P(t > b)`` for
    items whose coverage confidence is high enough for the existing reviewer.

    The policy is adaptive because wider posteriors automatically lower ``a``
    and raise ``b``.  It keeps the existing charge as an upper bound and the
    existing limit as a lower bound, so it only moves decisions toward fairness.
    """

    max_charge_fraud_risk: float = 0.01
    max_fair_rejection_risk: float = 0.05
    stated_limit_margin: float = 0.001

    def __post_init__(self) -> None:
        for name in ("max_charge_fraud_risk", "max_fair_rejection_risk"):
            value = getattr(self, name)
            if not 0 < value < 1:
                raise ValueError(f"{name} must be between 0 and 1")
        if self.stated_limit_margin < 0:
            raise ValueError("stated_limit_margin must be non-negative")

    def charge(self, est: Estimate, opp: Opponents) -> float:
        if est.median <= 0 or est.p_covered <= 1 - self.max_charge_fraud_risk:
            return 0.0
        if est.stated_value is not None:
            return _floor_cents(est.stated_value)

        # For a > 0, P(a > t) includes the point mass P(t = 0) = 1 - p_covered.
        # If that alone exhausts the risk budget, no positive charge is feasible.
        positive_quantile = 1 - (1 - self.max_charge_fraud_risk) / est.p_covered
        fair_cap = math.exp(math.log(est.median) + est.sigma * norm.ppf(positive_quantile))
        return _floor_cents(min(charge(est, opp), fair_cap))

    def limit(self, est: Estimate, opp: Opponents) -> float:
        if est.p_covered < LIMIT_MIN_P_COVERED or est.median <= 0:
            return 0.0
        if est.stated_value is not None:
            return _ceil_cents(est.stated_value * (1 + self.stated_limit_margin))

        # Choose b so P(t > b) <= the rejection-risk budget.  This is a
        # conservative guarantee: whenever b >= t, every fair a <= t is accepted.
        positive_quantile = 1 - self.max_fair_rejection_risk / est.p_covered
        fair_floor = math.exp(math.log(est.median) + est.sigma * norm.ppf(positive_quantile))
        return _ceil_cents(max(limit(est, opp), fair_floor))

    def decide(self, estimates: list[Estimate], opp: Opponents) -> list[Submission]:
        return [
            Submission(
                position=est.position,
                charge=self.charge(est, opp),
                limit=self.limit(est, opp),
            )
            for est in estimates
        ]


ADAPTIVE_FAIR = AdaptiveFairPolicy()
