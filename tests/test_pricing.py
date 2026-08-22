from scipy.stats import lognorm

from c2f.models import Estimate, Opponents
from c2f.pricing import charge, limit

TIGHT = Opponents(charge_sigma=0.1, limit_sigma=0.1, charge_bias=-0.1, limit_bias=-0.1)
BLIND = Opponents(charge_sigma=100.0, limit_sigma=100.0)


def est(sigma: float = 0.2):
    return Estimate(position=1, p_covered=1.0, median=100.0, sigma=sigma)


def test_uncovered_is_zero():
    e = Estimate(position=1, p_covered=0.0, median=100.0, sigma=0.2)
    assert charge(e) == 0.0 and limit(e) == 0.0


def test_limit_is_prior_third_quantile_when_opponents_uninformative():
    assert abs(limit(est(), BLIND) - lognorm(s=0.2, scale=100).ppf(1 / 3)) < 0.5


def test_limit_rises_with_precise_fair_opponents():
    assert limit(est(), BLIND) < limit(est(), TIGHT)
    assert limit(est(), TIGHT) > 100  # their a is as informative as our prior


def test_charge_below_median_and_tighter_posterior_moves_closer():
    loose, tight = est(), est(sigma=0.05)
    assert charge(loose, TIGHT) < charge(tight, TIGHT) < 100


def test_charge_fair_only_matches_hazard_rule_against_tight_opponents():
    # argmax a * P(t >= a) for sigma 0.2 is 0.777 * median (docs/math.md table)
    assert abs(charge(est(), TIGHT) - 77.7) < 1.0


def test_sloppy_opponents_raise_charge():
    sloppy = Opponents(limit_bias=0.3, limit_sigma=0.3)
    assert charge(est(), sloppy) > charge(est(), TIGHT)


def test_benchmarks_zero_when_uncovered_and_ordered_when_covered():
    from c2f.strategies import BENCHMARKS

    uncovered = Estimate(position=1, p_covered=0.0, median=100.0, sigma=0.2)
    for fn in BENCHMARKS.values():
        assert fn(uncovered) == (0.0, 0.0)
    for name in ("margin", "quantile"):
        a, b = BENCHMARKS[name](est())
        assert a < 100 < b, name


def test_stated_value_is_charged_exactly_and_accepted_with_margin():
    e = Estimate(position=1, p_covered=1.0, median=420.0, sigma=0.2, stated_value=420.0)
    assert charge(e) == 420.0
    assert 420.0 < limit(e) <= 420.0 * 1.02
