from c2f import calibrate
from c2f.models import Estimate


def test_shift_per_kind_and_sigma_floor(monkeypatch):
    monkeypatch.setattr(
        calibrate,
        "residuals",
        lambda exclude_game=None: (
            {"service": [0.5, 0.3, 0.7, 0.5, 0.5], "goods": [-0.2, -0.1]},
            {"sanitaer": [0.3, 0.4, 0.5]},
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
