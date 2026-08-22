from c2f import calibrate
from c2f.models import Estimate, LineItem


def test_shift_per_kind_and_sigma_floor(monkeypatch):
    monkeypatch.setattr(
        calibrate,
        "residuals",
        lambda exclude_game=None, medians=None, games=None: (
            {"service": [0.5, 0.3, 0.7, 0.5, 0.5], "goods": [-0.2, -0.1]},
            {"sanitaer": [0.3, 0.4, 0.5]},
            {("sanitaer", "h"): [0.0, 0.0, 0.0]},
        ),
    )
    cal = calibrate.calibration()
    assert abs(cal.shift("service") - 0.5) < 1e-9
    assert cal.shift("goods") == 0.0  # too few observations
    assert 0.1 < cal.sigma_floor < 0.2
    e = Estimate(position=1, p_covered=1, median=100, sigma=0.1, kind="service")
    assert cal.apply(e).median == round(100 * 2.718281828**0.5, 2)
    assert cal.apply(e).sigma == cal.sigma_floor
    stated = Estimate(position=2, p_covered=1, median=100, sigma=0.1, stated_value=100)
    assert cal.apply(stated).median == 100
    # trade x unit bucket beats the trade shift, which beats the kind shift
    assert cal.shift("service", "sanitaer") > 0.3
    assert cal.shift("service", "sanitaer", unit="hrs") < cal.shift("service", "sanitaer")
    item = LineItem(position=3, description="Pipe repair", quantity=2, unit="h")
    assert cal.apply(e, item).trade == "sanitaer"


def test_censored_shift_respects_one_sided_bounds():
    lower = [calibrate.CensoredResidual(0.5, None) for _ in range(10)]
    upper = [calibrate.CensoredResidual(None, -0.5) for _ in range(10)]
    assert calibrate.censored_shift(lower, strength=0) > 0.5
    assert calibrate.censored_shift(upper, strength=0) < -0.5
