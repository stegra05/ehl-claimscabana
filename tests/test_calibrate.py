from c2f import calibrate
from c2f.models import Estimate, LineItem


def test_spread_floors_sigma_and_normalises_the_trade(monkeypatch):
    monkeypatch.setattr(calibrate, "residuals", lambda exclude_game=None: [0.1, -0.1, 0.2, -0.2])
    cal = calibrate.calibration()
    assert 0.15 < cal.spread < 0.16
    assert cal.sigma_floor == cal.spread
    e = Estimate(position=1, p_covered=1, median=100, sigma=0.1, kind="service")
    item = LineItem(position=1, description="Pipe repair", quantity=2, unit="h")
    applied = cal.apply(e, item)
    assert applied.median == 100  # the median is what the voices said, never shifted
    assert applied.sigma == cal.sigma_floor
    assert applied.trade == "sanitaer"


def test_a_stated_value_only_gets_the_trade(monkeypatch):
    monkeypatch.setattr(calibrate, "residuals", lambda exclude_game=None: [0.4, 0.4, 0.4])
    cal = calibrate.calibration()
    stated = Estimate(position=2, p_covered=1, median=100, sigma=0.1, stated_value=100)
    assert cal.apply(stated).median == 100
    assert cal.apply(stated).sigma == 0.1


def test_no_reviewed_game_leaves_the_default_spread(monkeypatch):
    monkeypatch.setattr(calibrate, "residuals", lambda exclude_game=None: [])
    assert calibrate.calibration().spread == calibrate.DEFAULT_SPREAD
