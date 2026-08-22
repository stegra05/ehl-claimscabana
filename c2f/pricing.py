"""Turn a posterior over t into the charge price a and the acceptance limit b.

Derivations and numbers in docs/math.md.
"""

import numpy as np
from scipy.stats import norm

from c2f.models import Estimate, Opponents, Submission

# Reject when P(t >= a | a) < 2/3: wrongful rejection costs 0.5a extra, accepting fraud costs a.
REJECT_BELOW = 2 / 3
_Z = norm.ppf(REJECT_BELOW)
# Coverage doubt: an uncovered item has t = 0, so P(t >= a) <= p_covered. Below 2/3 reject all.
# Charging an uncovered item costs nothing directly; charge when coverage is more likely than not.
LIMIT_MIN_P_COVERED = REJECT_BELOW
CHARGE_MIN_P_COVERED = 0.5
# Known t (value stated in policy or description): charge exactly t, accept up to t plus a
# small margin so a fair charge of exactly t is never rejected.
STATED_LIMIT_MARGIN = 0.01
DEFAULT_OPPONENTS = Opponents()


def charge(est: Estimate, opp: Opponents = DEFAULT_OPPONENTS) -> float:
    """Maximize expected income a * [1{a <= t} + 1{a > t} P(b_opp >= a | t)] over a grid.

    Integrates over our posterior on t and the opponents' limit model. Fraud (a > t) is only
    worth it if opponents' limits are loose; with tight opponents this collapses to the
    fair-only rule argmax a * P(t >= a).
    """
    if est.p_covered < CHARGE_MIN_P_COVERED or est.median <= 0:
        return 0.0
    if est.stated_value:
        return round(est.stated_value, 2)
    mu = np.log(est.median)
    # Quadrature over log t: Gauss-Hermite-like via evenly spaced quantiles.
    q = (np.arange(200) + 0.5) / 200
    log_t = mu + est.sigma * norm.ppf(q)
    log_a = np.linspace(mu - 1.6, mu + 0.7, 600)
    excess = log_a[:, None] - log_t[None, :]  # log(a / t)
    p_paid = np.where(excess <= 0, 1.0, norm.sf(excess, loc=opp.limit_bias, scale=opp.limit_sigma))
    income = np.exp(log_a) * p_paid.mean(axis=1)
    return round(float(np.exp(log_a[np.argmax(income)])), 2)


def limit(est: Estimate, opp: Opponents = DEFAULT_OPPONENTS) -> float:
    """Largest a with P(t >= a | a) >= 2/3, treating the opponent's a as a noisy signal of t.

    Prior log t ~ N(mu, s^2), signal log a = log t + N(bias, sx^2). Normal conjugacy gives a
    closed form. As sx -> inf this is the prior 1/3 quantile; precise fair opponents push b up.
    """
    if est.p_covered < LIMIT_MIN_P_COVERED or est.median <= 0:
        return 0.0
    if est.stated_value:
        return round(est.stated_value * (1 + STATED_LIMIT_MARGIN), 2)
    s2, sx2 = est.sigma**2, opp.charge_sigma**2
    w = s2 / (s2 + sx2)
    sd = np.sqrt(s2 * sx2 / (s2 + sx2))
    log_b = np.log(est.median) - (_Z * sd + w * opp.charge_bias) / (1 - w)
    return round(float(np.exp(log_b)), 2)


def decide(estimates: list[Estimate], opp: Opponents = DEFAULT_OPPONENTS) -> list[Submission]:
    return [
        Submission(position=e.position, charge=charge(e, opp), limit=limit(e, opp))
        for e in estimates
    ]
