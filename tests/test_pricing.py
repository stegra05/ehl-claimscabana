from c2f.models import Estimate
from c2f.pricing import charge, limit


def est(**kw):
    return Estimate(position=1, covered=True, median=100.0, sigma=0.2, **kw)


def test_uncovered_is_zero():
    e = Estimate(position=1, covered=False, median=100.0, sigma=0.2)
    assert charge(e) == 0.0 and limit(e) == 0.0


def test_limit_below_median():
    assert 80 < limit(est()) < 100


def test_charge_below_median_and_tighter_posterior_moves_closer():
    loose, tight = est(), Estimate(position=1, covered=True, median=100.0, sigma=0.05)
    assert charge(loose) < charge(tight) < 100


def test_sloppy_opponents_raise_charge():
    assert charge(est(), p_opponent_accepts_fraud=0.9) > charge(est())
