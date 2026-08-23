import math

import pytest

from c2f.assess import ESCALATE_CUTOFF, ItemAssessment, aggregate, point_estimate


def pe(prices: list[float]) -> float:
    return point_estimate(prices)


def test_agreeing_voices_keep_the_median():
    assert pe([480.0, 500.0, 520.0, 510.0]) == pytest.approx(math.sqrt(500 * 510))


def test_no_voices_price_nothing():
    assert point_estimate([]) == 0.0


def test_expensive_line_escalates_onto_the_two_highest():
    # game 62 position 1: three Gemini voices low, Luna high, the expert paid at least 8,505
    assert pe([1425.0, 3500.0, 3500.0, 13000.0]) == pytest.approx(math.sqrt(3500 * 13000))


def test_cheap_line_needs_a_wider_disagreement_to_escalate():
    # 1.5x apart, below the cutoff: the median stands
    assert pe([100.0, 100.0, 120.0, 150.0]) == pytest.approx(math.sqrt(100 * 120))
    # the same shape above the cutoff escalates
    assert pe([1000.0, 1000.0, 1200.0, 1500.0]) == pytest.approx(math.sqrt(1200 * 1500))


def test_cheap_line_escalates_once_the_voices_are_far_apart():
    assert pe([100.0, 100.0, 100.0, 400.0]) == pytest.approx(200.0)


def test_tightly_agreeing_cheap_line_is_trimmed():
    assert pe([50.0, 50.0, 50.0, 55.0]) == pytest.approx(50.0 * 0.85)


def test_trim_stops_at_the_threshold():
    assert pe([200.0, 200.0, 200.0, 210.0]) == pytest.approx(200.0)


def test_escalation_wins_over_trim_on_a_split_cheap_line():
    assert pe([20.0, 20.0, 20.0, 90.0]) == pytest.approx(math.sqrt(20 * 90))


def test_cutoff_is_read_off_the_unescalated_median():
    below = [ESCALATE_CUTOFF - 100] * 3 + [ESCALATE_CUTOFF * 1.5]
    assert pe(below) == pytest.approx(ESCALATE_CUTOFF - 100)  # 1.8x apart, below 2.0


def _assessment(position: int, median: float) -> ItemAssessment:
    return ItemAssessment(
        position=position,
        p_covered=1.0,
        price_p10=median * 0.8,
        price_median=median,
        price_p90=median * 1.2,
        stated_value=None,
        cap_kind="none",
        cap_amount=None,
        trade="maler",
        kind="service",
        reasoning="x",
    )


def test_aggregate_uses_the_escalated_point_and_the_unescalated_spread():
    runs = [[_assessment(1, m)] for m in (1000.0, 1000.0, 1200.0, 1500.0)]
    [estimate] = aggregate(runs)
    assert estimate.median == pytest.approx(round(math.sqrt(1200 * 1500), 2))
    assert estimate.p_covered == 1.0
    # dispersion is measured around the voices' own median (1100), not around the escalated point
    logs = [math.log(m) for m in (1000.0, 1000.0, 1200.0, 1500.0)]
    centre = math.log(1100.0)
    between = sum((x - centre) ** 2 for x in logs) / len(logs)
    assert estimate.sigma >= math.sqrt(between)


def test_the_trim_only_fires_above_the_coverage_gate():
    """Below the gate t = 0, every charge is fraud by construction and there is no threshold
    to stay under, so trimming would only shrink a free bet."""
    agreeing_cheap = [50.0, 50.0, 50.0, 55.0]
    assert point_estimate(agreeing_cheap, p_covered=1.0) == pytest.approx(50.0 * 0.85)
    assert point_estimate(agreeing_cheap, p_covered=0.3) == pytest.approx(50.0)


def test_coverage_does_not_gate_the_escalation():
    """An expensive line the voices disagree on is escalated whatever the coverage call: the
    charge below the gate is still our own price level, just bet rather than believed."""
    split = [1000.0, 1000.0, 1200.0, 1500.0]
    assert point_estimate(split, p_covered=0.1) == pytest.approx(math.sqrt(1200 * 1500))
