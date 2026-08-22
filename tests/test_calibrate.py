from c2f import calibrate
from c2f.models import Estimate, LineItem


def test_items_without_positive_fair_evidence_do_not_calibrate_price():
    item = {
        "median": 100.0,
        "stated_value": None,
        "t_lo": 0.0,
        "t_hi": 80.0,
    }
    assert calibrate.residual(item) is None


def test_calibration_config_is_validated():
    try:
        calibrate.CalibrationConfig(min_local_items=0)
    except ValueError:
        pass
    else:
        raise AssertionError("invalid sparse-data threshold was accepted")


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
