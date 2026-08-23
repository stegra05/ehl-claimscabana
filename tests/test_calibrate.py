import json

from c2f import calibrate
from c2f.assess import ASSESSMENT_VERSION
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

    kinds, _, _ = calibrate.residuals()

    assert len(kinds["service"]) == 1
    assert kinds["service"][0] < 0.1
    assert len(calibrate.residuals(assessment_version=None)[0]["service"]) == 3


def test_residual_skips_an_item_whose_stated_cap_bound_the_charge():
    """The field then settled the cap, not our median, the same way a stated value is skipped."""
    item = {"position": 1, "description": "Stolen watch", "verdict": "fair", "t_lo": 3000.0}
    assert calibrate.residual(item | {"t_hi": 3022.0, "median": 7500.0, "cap": 3000.0}) is None
    assert calibrate.residual(item | {"t_hi": 3022.0, "median": 2000.0, "cap": 3000.0}) is not None
