"""Turn a posterior over t into the charge price a and the acceptance limit b.

See docs/research.md sections 3 and 4 for the derivation.
"""

import numpy as np
from scipy.stats import lognorm

from c2f.models import Estimate, Submission

# Reject when P(t >= a) < 2/3: the wrongful-reject penalty is 0.5a, accepting fraud costs a.
ACCEPT_QUANTILE = 1 / 3


def charge(est: Estimate, p_opponent_accepts_fraud: float = 0.0) -> float:
    """Maximize a * [P(t >= a) + P(t < a) * p_opp] over a grid."""
    if not est.covered or est.median <= 0:
        return 0.0
    dist = lognorm(s=est.sigma, scale=est.median)
    grid = np.linspace(0.2 * est.median, 2.0 * est.median, 2000)
    fair = dist.sf(grid)
    income = grid * (fair + (1 - fair) * p_opponent_accepts_fraud)
    return round(float(grid[np.argmax(income)]), 2)


def limit(est: Estimate) -> float:
    if not est.covered or est.median <= 0:
        return 0.0
    return round(float(lognorm(s=est.sigma, scale=est.median).ppf(ACCEPT_QUANTILE)), 2)


def decide(estimates: list[Estimate]) -> list[Submission]:
    return [Submission(position=e.position, charge=charge(e), limit=limit(e)) for e in estimates]
