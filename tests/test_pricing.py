from scipy.stats import lognorm

from c2f.models import Estimate, Submission
from c2f.pricing import (
    COVERED_CHARGE_MULT,
    STATED_LIMIT_MARGIN,
    UNCOVERED_CHARGE,
    UNCOVERED_CHARGE_MULT,
    charge,
    decide,
    guard_limits,
    limit,
)


def est(sigma: float = 0.2):
    return Estimate(position=1, p_covered=1.0, median=100.0, sigma=sigma)


def test_uncovered_still_charges_and_never_accepts():
    """Rejected fraud costs the issuer nothing, so charging an uncovered item is free upside;
    the limit stays 0 because an uncovered item can never be fair."""
    e = Estimate(position=1, p_covered=0.0, median=100.0, sigma=0.2)
    assert charge(e) == UNCOVERED_CHARGE_MULT * 100.0 and limit(e) == 0.0


def test_uncovered_charge_scales_with_the_item():
    """A flat amount is wasted on a cheap item and leaves most of an expensive one behind:
    +36878 of income over the 100 reviewed items below the gate."""
    cheap = Estimate(position=1, p_covered=0.0, median=30.0, sigma=0.2)
    dear = Estimate(position=1, p_covered=0.0, median=3000.0, sigma=0.2)
    assert charge(cheap) < UNCOVERED_CHARGE < charge(dear)


def test_covered_items_are_charged_what_we_think_they_are_worth():
    covered = Estimate(position=1, p_covered=1.0, median=100.0, sigma=0.2)
    uncovered = Estimate(position=1, p_covered=0.0, median=100.0, sigma=0.2)
    assert charge(covered) == COVERED_CHARGE_MULT * 100.0
    # Below the gate the charge is the same number: rejected fraud costs the issuer nothing, so
    # there is no haircut to pay for. What the gate still decides is the limit, not the charge.
    assert charge(uncovered) == UNCOVERED_CHARGE_MULT * 100.0
    assert limit(uncovered, own_charge=charge(uncovered)) == 0.0


def test_coverage_doubt_outranks_a_stated_value():
    """A stated value says what t is *given coverage*. Below the gate we believe t = 0 whatever
    the papers say, so the fraud bet stays at our own price level instead of nine times it."""
    doubted = Estimate(position=1, p_covered=0.2, median=100.0, sigma=0.2, stated_value=900.0)
    assert charge(doubted) == UNCOVERED_CHARGE_MULT * 100.0
    covered = Estimate(position=1, p_covered=0.9, median=100.0, sigma=0.2, stated_value=900.0)
    assert charge(covered) == 900.0


def test_charge_ignores_the_per_item_spread():
    """The LLM's own sigma moved neither decision on any reviewed game, so the rule does not
    read it. Keeping it would reintroduce the per-item Myerson grid this replaced."""
    tight = Estimate(position=1, p_covered=1.0, median=100.0, sigma=0.05)
    loose = Estimate(position=1, p_covered=1.0, median=100.0, sigma=0.8)
    assert charge(tight) == charge(loose)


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


def test_stated_value_is_charged_exactly_and_accepted_with_margin():
    e = Estimate(position=1, p_covered=1.0, median=420.0, sigma=0.2, stated_value=420.0)
    assert charge(e) == 420.0
    assert 420.0 < limit(e) <= 420.0 * 1.02


def test_uninsured_case_charges_market_median_and_rejects_all():
    e1 = Estimate(position=1, p_covered=0.0, median=1200.0, sigma=0.2)
    e2 = Estimate(position=2, p_covered=0.1, median=45.0, sigma=0.2)
    e3 = Estimate(position=3, p_covered=0.0, median=0.0, sigma=0.2)
    subs = decide([e1, e2, e3])
    assert subs[0].charge == 1200.0 and subs[0].limit == 0.0
    assert subs[1].charge == 45.0 and subs[1].limit == 0.0
    assert subs[2].charge == UNCOVERED_CHARGE and subs[2].limit == 0.0  # nothing to scale


def watch(median: float = 7500.0, **fields) -> Estimate:
    return Estimate(position=1, p_covered=1.0, median=median, sigma=0.3, **fields)


def test_a_stated_cap_binds_charge_and_limit():
    """t = min(value, ceiling): a sub-limit the documents put a number on is a known t."""
    capped = watch(cap_kind="per_item_sublimit", cap=3000.0)
    ceiling = 3000.0 * (1 + STATED_LIMIT_MARGIN)
    assert charge(capped) == 3000.0
    assert 3000.0 < limit(capped, own_charge=charge(capped)) <= ceiling
    # the smaller of a stated value and a stated cap is the one that binds
    stated = capped.model_copy(update={"stated_value": 12000.0})
    assert charge(stated) == 3000.0 and 3000.0 < limit(stated) <= ceiling


def test_an_unknown_per_item_sublimit_changes_nothing():
    """The amount lives in the hidden schedule and differs per case (games 10, 27 and 44), so an
    unknown ceiling leaves both the charge and the limit at the value."""
    unknown = watch(cap_kind="per_item_sublimit")
    assert charge(unknown) == 7500.0
    assert limit(unknown, own_charge=7500.0) == 7500.0


def test_an_agreed_value_leaves_charge_and_limit_uncapped():
    """A valuables schedule replaces the sub-limit (game 41)."""
    scheduled = watch(median=12000.0, cap_kind="agreed_value")
    assert charge(scheduled) == 12000.0
    assert limit(scheduled, own_charge=12000.0) == 12000.0


def test_a_plain_service_line_has_no_ceiling():
    [sub] = decide([Estimate(position=1, p_covered=1.0, median=9000.0, sigma=0.2)])
    assert sub.charge == 9000.0 and sub.limit == 9000.0


def test_known_ceilings_are_reapplied_after_post_processing():
    submissions = [Submission(position=p, charge=100, limit=9000) for p in (1, 2, 3, 4)]
    estimates = [
        Estimate(position=1, p_covered=1, median=100, sigma=0.2),
        Estimate(position=2, p_covered=1, median=420, sigma=0.2, stated_value=420),
        watch(cap_kind="per_item_sublimit", cap=3000.0).model_copy(update={"position": 3}),
    ]
    guarded = guard_limits(submissions, estimates)
    assert [submission.limit for submission in guarded] == [9000, 424.2, 3030, 9000]
