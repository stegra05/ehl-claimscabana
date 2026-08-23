import json

from c2f import calibrate
from c2f.assess import ASSESSMENT_VERSION
from c2f.models import Estimate, LineItem


def test_spread_floors_sigma_without_shifting_median(monkeypatch):
    monkeypatch.setattr(
        calibrate,
        "residuals",
        lambda exclude_game=None, assessment_version=ASSESSMENT_VERSION: [
            0.1,
            -0.1,
            0.2,
            -0.2,
        ],
    )
    cal = calibrate.calibration()
    assert 0.15 < cal.spread < 0.16
    assert cal.sigma_floor == cal.spread
    e = Estimate(position=1, p_covered=1, median=100, sigma=0.1, kind="service")
    item = LineItem(position=1, description="Pipe repair", quantity=2, unit="h")
    applied = cal.apply(e, item)
    assert applied.median == 100
    assert applied.sigma == cal.sigma_floor
    assert applied.trade == "sanitaer"


def test_stated_value_only_gets_trade_normalisation():
    cal = calibrate.Calibration(spread=0.4)
    stated = Estimate(position=2, p_covered=1, median=100, sigma=0.1, stated_value=100)
    applied = cal.apply(stated)
    assert applied.median == 100
    assert applied.sigma == 0.1


def test_residuals_only_use_the_current_assessment_version(tmp_path, monkeypatch):
    def game(game_id, version, median):
        return {
            "game_id": game_id,
            "assessment_version": version,
            "items": [
                {
                    "position": 1,
                    "description": "Plain repair work",
                    "unit": "pcs",
                    "median": median,
                    "stated_value": None,
                    "t_lo": 100.0,
                    "t_hi": 120.0,
                    "verdict": "fair",
                    "kind": "service",
                    "trade": "",
                }
            ],
        }

    log = tmp_path / "games.jsonl"
    log.write_text(
        "\n".join(
            [
                json.dumps(game(1, "old-prompt", 50.0)),
                json.dumps(game(2, ASSESSMENT_VERSION, 100.0)),
                json.dumps(game(3, None, 25.0)),
            ]
        )
    )
    monkeypatch.setattr(calibrate, "games_path", lambda: log)

    values = calibrate.residuals()

    assert len(values) == 1
    assert values[0] < 0.1
    assert len(calibrate.residuals(assessment_version=None)) == 3


def test_residual_skips_an_item_whose_stated_cap_bound_the_charge():
    """The field then settled the cap, not our median, the same way a stated value is skipped."""
    item = {"position": 1, "description": "Stolen watch", "verdict": "fair", "t_lo": 3000.0}
    assert calibrate.residual(item | {"t_hi": 3022.0, "median": 7500.0, "cap": 3000.0}) is None
    assert calibrate.residual(item | {"t_hi": 3022.0, "median": 2000.0, "cap": 3000.0}) is not None


def test_no_current_reviews_uses_default_spread(monkeypatch):
    monkeypatch.setattr(
        calibrate,
        "residuals",
        lambda exclude_game=None, assessment_version=ASSESSMENT_VERSION: [],
    )
    assert calibrate.calibration().spread == calibrate.DEFAULT_SPREAD
