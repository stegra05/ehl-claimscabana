"""Turn a posterior over t into the charge price a and the acceptance limit b.

Derivations and numbers in docs/math.md.
"""

import numpy as np
from scipy.stats import norm

from c2f.models import Estimate, Opponents, Submission

# Reject when P(t >= a | a) < 2/3: wrongful rejection costs 0.5a extra, accepting fraud costs a.
REJECT_BELOW = 2 / 3
# How far off our medians are in log space, before any game is on record (c2f/calibrate.py
# measures it from the recovered t bounds and passes the fitted value in).
DEFAULT_SPREAD = 0.5
# Coverage doubt: an uncovered item has t = 0, so P(t >= a) <= p_covered. Below 2/3 reject all.
# Charging an uncovered item costs nothing directly: rejected fraud pays 0 and there is no
# issuer penalty, and about a fifth of the field pays (c2f/accept.py measures the share).
# 130 EUR was the level measured over games 1 to 5 and it still wins on game 8.
CHARGE_MIN_P_COVERED = 0.5
UNCOVERED_CHARGE = 130.0
# Known t (value stated in policy or description): charge exactly t, accept up to t plus a
# small margin so a fair charge of exactly t is never rejected.
STATED_LIMIT_MARGIN = 0.01
DEFAULT_OPPONENTS = Opponents()
# Quadrature over log t and the grid of candidate charges, in log space around the median.
_QUANTILES = (np.arange(200) + 0.5) / 200
_GRID = np.linspace(-1.6, 0.7, 600)


def charge(est: Estimate, opp: Opponents = DEFAULT_OPPONENTS) -> float:
    """Maximize expected income a * [1{a <= t} + 1{a > t} P(b_opp >= a | t)] over a grid.

    Integrates over our posterior on t and the opponents' limit model. Fraud (a > t) is only
    worth it if opponents' limits are loose; with tight opponents this collapses to the
    fair-only rule argmax a * P(t >= a).

    An uncovered item is charged a flat amount, not a multiple of our own median: the
    calibration shift has already moved the median, and scaling the charge to it stacks two
    aggressive adjustments and pushes fair items over t (docs/bench.md, decision 26).
    """
    if est.p_covered < CHARGE_MIN_P_COVERED:
        return UNCOVERED_CHARGE
    if est.median <= 0:
        return 0.0
    if est.stated_value:
        return round(est.stated_value, 2)
    mu = np.log(est.median)
    log_t = mu + est.sigma * norm.ppf(_QUANTILES)
    log_a = mu + _GRID
    excess = log_a[:, None] - log_t[None, :]  # log(a / t)
    p_paid = np.where(excess <= 0, 1.0, norm.sf(excess, loc=opp.limit_bias, scale=opp.limit_sigma))
    income = np.exp(log_a) * p_paid.mean(axis=1)
    return round(float(np.exp(log_a[np.argmax(income)])), 2)


def limit(est: Estimate, spread: float = DEFAULT_SPREAD) -> float:
    """Largest b with P(t >= b) >= 2/3, under the accuracy our medians actually have.

    t is 0 with probability 1 - p_covered and lognormal(median, spread) otherwise, so
    P(t >= b) = p_covered P(t >= b | covered): the rule needs the (2/3 / p_covered) quantile
    of the covered part, and no b is safe once p_covered drops to 2/3.

    `spread` is the measured log error of our medians (c2f/calibrate.py), not the sigma the
    assessment reports. Games 1 to 8 put it at 0.76 against a reported 0.4 to 0.5, so the
    posterior was overconfident by more than half. The opponent's charge is deliberately not
    used as a signal about t: the field mixes teams charging well under t with teams charging
    well over it, and fitting that as one Gaussian around t lifted b above our own median.
    """
    if est.median <= 0:
        return 0.0
    if est.stated_value:
        return round(est.stated_value * (1 + STATED_LIMIT_MARGIN), 2)
    if est.p_covered <= REJECT_BELOW:
        return 0.0
    quantile = REJECT_BELOW / est.p_covered
    return round(float(est.median * np.exp(-spread * norm.ppf(quantile))), 2)


def decide(estimates: list[Estimate], spread: float = DEFAULT_SPREAD) -> list[Submission]:
    return [
        Submission(position=e.position, charge=charge(e), limit=limit(e, spread)) for e in estimates
    ]
