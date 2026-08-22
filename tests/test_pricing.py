from scipy.stats import lognorm

from c2f.models import Estimate, Opponents
from c2f.pricing import UNCOVERED_CHARGE, charge, limit

TIGHT = Opponents(charge_sigma=0.1, limit_sigma=0.1, charge_bias=-0.1, limit_bias=-0.1)
BLIND = Opponents(charge_sigma=100.0, limit_sigma=100.0)


def est(sigma: float = 0.2):
    return Estimate(position=1, p_covered=1.0, median=100.0, sigma=sigma)


def test_uncovered_still_charges_and_never_accepts():
    """Rejected fraud costs the issuer nothing, so a flat charge on an uncovered item is
    free upside; the limit stays 0 because an uncovered item can never be fair."""
    e = Estimate(position=1, p_covered=0.0, median=100.0, sigma=0.2)
    assert charge(e) == UNCOVERED_CHARGE and limit(e) == 0.0


def test_charge_falls_as_coverage_doubt_falls_away():
    """A covered item is priced under t; an uncovered one gets the flat charge."""
    covered = Estimate(position=1, p_covered=1.0, median=100.0, sigma=0.2)
    uncovered = Estimate(position=1, p_covered=0.0, median=100.0, sigma=0.2)
    assert charge(covered) < 100 < charge(uncovered) == UNCOVERED_CHARGE


def test_limit_is_the_third_quantile_of_the_measured_spread():
    assert abs(limit(est(), 0.2) - lognorm(s=0.2, scale=100).ppf(1 / 3)) < 0.5


def test_limit_falls_as_our_medians_prove_less_accurate():
    assert limit(est(), 0.22) < limit(est(), 0.15) < limit(est(), 0.05) < 100
    assert limit(est(), 0.8) == limit(est(), 0.22)  # capped at SPREAD_CAP
    assert limit(est()) >= 90.0  # target >= 0.90 of median


def test_limit_tightens_with_coverage_doubt_and_dies_at_two_thirds():
    doubtful = Estimate(position=1, p_covered=0.8, median=100.0, sigma=0.2)
    assert 0 < limit(doubtful, 0.2) < limit(est(), 0.2)
    assert limit(Estimate(position=1, p_covered=2 / 3, median=100.0, sigma=0.2), 0.2) == 0.0


def test_charge_below_median_and_tighter_posterior_moves_closer():
    loose, tight = est(), est(sigma=0.05)
    assert charge(loose) < charge(tight) < 100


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


def test_uninsured_case_charges_market_median_and_rejects_all():
    from c2f.pricing import decide

    e1 = Estimate(position=1, p_covered=0.0, median=1200.0, sigma=0.2)
    e2 = Estimate(position=2, p_covered=0.1, median=45.0, sigma=0.2)
    e3 = Estimate(position=3, p_covered=0.0, median=0.0, sigma=0.2)
    subs = decide([e1, e2, e3])
    assert subs[0].charge == 1200.0 and subs[0].limit == 0.0
    assert subs[1].charge == 45.0 and subs[1].limit == 0.0
    assert subs[2].charge == UNCOVERED_CHARGE and subs[2].limit == 0.0


def test_valuables_limit_is_wide():
    from c2f.pricing import VALUABLES_LIMIT_MULT, limit

    watch = Estimate(position=1, p_covered=1.0, median=1400, sigma=0.5, trade="wertsachen_kunst")
    assert limit(watch) == 1400 * VALUABLES_LIMIT_MULT
    stated = watch.model_copy(update={"stated_value": 420.0})
    assert limit(stated) < 430
