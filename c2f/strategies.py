"""Pricing strategies: Estimate -> (charge a, limit b). Naive ones serve as benchmarks.

All of them take the same lognormal posterior (median, sigma); they differ only in how they
turn it into a and b. Uncovered items always get (0, 0).
"""

from collections.abc import Callable

from scipy.stats import lognorm

from c2f.models import Estimate, Opponents
from c2f.monte_carlo import decide as decide_monte_carlo
from c2f.pricing import DEFAULT_SPREAD, charge, limit

Strategy = Callable[[Estimate], tuple[float, float]]


def default(est: Estimate) -> tuple[float, float]:
    """Submit nothing. Earns nothing, pays 1.5a on every fair charge received."""
    return 0.0, 0.0


def median(est: Estimate) -> tuple[float, float]:
    """Point estimate on both sides: a = b = median."""
    return est.median, est.median


def margin(est: Estimate) -> tuple[float, float]:
    """Fixed safety margin: charge 15% under, accept 15% over the median."""
    return 0.85 * est.median, 1.15 * est.median


def quantile(est: Estimate) -> tuple[float, float]:
    """Use the posterior's 10% and 90% quantiles, like reading low/high off a price table."""
    d = lognorm(s=est.sigma, scale=est.median)
    return float(d.ppf(0.1)), float(d.ppf(0.9))


def greedy(est: Estimate) -> tuple[float, float]:
    """Overcharge and hope, reject anything above our own estimate."""
    return 1.3 * est.median, est.median


def model(spread: float = DEFAULT_SPREAD) -> Strategy:
    """Expected-value rules from docs/math.md, with our measured price accuracy."""
    return lambda est: (charge(est), limit(est, spread))


def monte_carlo(opp: Opponents | None = None) -> Strategy:
    """Sample the full posterior and game payoff instead of using the analytic approximation."""
    o = opp or Opponents()

    def submit(est: Estimate) -> tuple[float, float]:
        sub = decide_monte_carlo([est], o)[0]
        return sub.charge, sub.limit

    return submit


def uncovered_to_zero(strategy: Strategy) -> Strategy:
    return lambda est: strategy(est) if est.p_covered >= 0.5 else (0.0, 0.0)


BENCHMARKS: dict[str, Strategy] = {
    name: uncovered_to_zero(fn)
    for name, fn in [
        ("default", default),
        ("median", median),
        ("margin", margin),
        ("quantile", quantile),
        ("greedy", greedy),
    ]
}
