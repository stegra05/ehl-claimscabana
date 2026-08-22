from c2f.models import Estimate, Opponents
from c2f.monte_carlo import decide


def estimate(p_covered: float = 1.0, stated_value: float | None = None) -> Estimate:
    return Estimate(
        position=1,
        p_covered=p_covered,
        median=100.0,
        sigma=0.2,
        stated_value=stated_value,
    )


def test_is_deterministic_and_respects_charge_coverage_threshold():
    first = decide([estimate(0.8)])[0]
    assert first == decide([estimate(0.8)])[0]
    assert first.charge > 0 and first.limit > 0
    assert decide([estimate(0.49)])[0].charge == 0


def test_lower_coverage_produces_a_stricter_review_limit():
    low = decide([estimate(0.2)], Opponents(coverage_error=0.1))[0]
    high = decide([estimate(0.9)], Opponents(coverage_error=0.1))[0]
    assert 0 <= low.limit < high.limit


def test_stated_value_keeps_the_live_safety_rule():
    sub = decide([estimate(1.0, stated_value=100.0)])[0]
    assert sub.charge == 100.0
    assert sub.limit == 101.0


def test_stated_value_below_the_coverage_cutoff_prices_the_known_value():
    """Under coverage doubt the sampler decides, using the stated value as the covered-case t."""
    sub = decide([estimate(0.55, stated_value=100.0)])[0]
    assert 0 < sub.limit < 101.0
