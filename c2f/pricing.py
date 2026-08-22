"""Turn a posterior over t into the charge price a and the acceptance limit b.

Derivations and numbers in docs/math.md.
"""

import numpy as np
from scipy.stats import norm

from c2f.models import Estimate, Opponents, Submission

# Reject when P(t >= a | a) < 2/3: wrongful rejection costs 0.5a extra, accepting fraud costs a.
REJECT_BELOW = 2 / 3
# How far off our medians are in log space for the limit rule. Capped at 0.22 so b >= 0.91 * median
# for covered items, avoiding severe 50% rejection penalties against fair competitors.
DEFAULT_SPREAD = 0.22
SPREAD_CAP = 0.22
# Coverage doubt: an uncovered item has t = 0, so P(t >= a) <= p_covered. Below 2/3 reject all.
# Charging an uncovered item costs nothing directly: rejected fraud pays 0 and there is no
# issuer penalty, and about a fifth of the field pays (c2f/accept.py measures the share).
# 175 EUR is the empirical revenue-maximizing flat charge level measured across games 1 to 16.
CHARGE_MIN_P_COVERED = 0.5
UNCOVERED_CHARGE = 175.0
# Known t (value stated in policy or description): charge exactly t, accept up to t plus a
# small margin so a fair charge of exactly t is never rejected.
STATED_LIMIT_MARGIN = 0.01
# Valuables and art without a stated value (a "premium" watch, a "high-value" painting) have
# no upper anchor: games 10 and 12 put t at 5x and 3x our median and the tight limit rejected
# nine fair charges each (19.5k and 6.6k in penalties). Over the reviewed valuables items,
# accepting everything would have cost 16k against 28k with the 0.91 rule; 4x sits where
# penalties are gone and the fraud we would pay is still bounded by the field's own prices.
VALUABLES_TRADE = "wertsachen_kunst"
VALUABLES_LIMIT_MULT = 4.0
DEFAULT_OPPONENTS = Opponents()
# Quadrature over log t and the grid of candidate charges, in log space around the median.
_QUANTILES = (np.arange(200) + 0.5) / 200
_GRID = np.linspace(-1.6, 0.7, 600)


def charge(
    est: Estimate,
    opp: Opponents = DEFAULT_OPPONENTS,
    uninsured_case: bool = False,
) -> float:
    """Maximize expected income a * [1{a <= t} + 1{a > t} P(b_opp >= a | t)] over a grid.

    Integrates over our posterior on t and the opponents' limit model. Fraud (a > t) is only
    worth it if opponents' limits are loose; with tight opponents this collapses to the
    fair-only rule argmax a * P(t >= a).

    If the entire case is uninsured, charges the item market median (or stated value / fallback)
    because t = 0 for all items and there is zero risk of turning fair payouts into fraud.
    """
    if uninsured_case:
        if est.stated_value:
            return round(est.stated_value, 2)
        if est.median > 0:
            return round(est.median, 2)
        return UNCOVERED_CHARGE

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


def limit(
    est: Estimate,
    spread: float = DEFAULT_SPREAD,
    own_charge: float | None = None,
    reject_below: float = REJECT_BELOW,
    spread_cap: float = SPREAD_CAP,
) -> float:
    """Largest b with P(t >= b) >= 2/3, under the accuracy our medians actually have.

    t is 0 with probability 1 - p_covered and lognormal(median, spread) otherwise, so
    P(t >= b) = p_covered P(t >= b | covered): the rule needs the (2/3 / p_covered) quantile
    of the covered part, and no b is safe once p_covered drops to 2/3.

    `spread` is capped at SPREAD_CAP (0.22) so b sits at ~0.91 * median for covered items.

    `reject_below` and `spread_cap` exist so c2f/scoreboard.py can retune the rule against
    played games without copying it. Production never passes them: leave them alone unless
    you are sweeping, and change the module constants instead.
    """
    if est.median <= 0:
        return 0.0
    if est.stated_value:
        return round(est.stated_value * (1 + STATED_LIMIT_MARGIN), 2)
    if est.p_covered <= reject_below:
        return 0.0
    if est.trade == VALUABLES_TRADE:
        return round(est.median * VALUABLES_LIMIT_MULT, 2)
    effective_spread = min(spread, spread_cap)
    quantile = reject_below / est.p_covered
    base_limit = round(float(est.median * np.exp(-effective_spread * norm.ppf(quantile))), 2)
    if own_charge is not None and est.p_covered >= 0.5:
        return max(base_limit, own_charge)
    return base_limit


def decide(estimates: list[Estimate], spread: float = DEFAULT_SPREAD) -> list[Submission]:
    uninsured_case = bool(estimates) and all(e.p_covered < CHARGE_MIN_P_COVERED for e in estimates)
    out = []
    for e in estimates:
        c = charge(e, uninsured_case=uninsured_case)
        b = limit(e, spread, own_charge=c)
        out.append(Submission(position=e.position, charge=c, limit=b))
    return out
