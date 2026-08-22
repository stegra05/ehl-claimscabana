import json
import math

from c2f import calibrate
from c2f.models import Estimate


def item(median, lower, upper, kind="service", trade="drying"):
    return {
        "median": median,
        "t_lo": lower,
        "t_hi": upper,
        "kind": kind,
        "trade": trade,
        "stated_value": None,
    }


def test_residual_is_zero_inside_observed_interval(tmp_path, monkeypatch):
    games = tmp_path / "games.jsonl"
    games.write_text(json.dumps({"items": [item(100, 80, 120)]}) + "\n")
    monkeypatch.setattr(calibrate, "GAMES", games)
    assert calibrate.residuals()[0]["residual"] == 0.0


def test_residual_corrects_both_underpricing_and_overpricing(tmp_path, monkeypatch):
    games = tmp_path / "games.jsonl"
    games.write_text(
        json.dumps({"items": [item(50, 100, 140), item(200, 80, 120, trade="electrical")]}) + "\n"
    )
    monkeypatch.setattr(calibrate, "GAMES", games)
    residuals = calibrate.residuals()
    assert math.isclose(residuals[0]["residual"], math.log(2))
    assert math.isclose(residuals[1]["residual"], math.log(120 / 200))


def test_trade_shift_is_partially_pooled_and_applied(tmp_path, monkeypatch):
    games = tmp_path / "games.jsonl"
    items = [item(50, 100, 140) for _ in range(3)]
    items += [item(100, 100, 140, trade="painting") for _ in range(3)]
    games.write_text(json.dumps({"items": items}) + "\n")
    monkeypatch.setattr(calibrate, "GAMES", games)
    got = calibrate.calibration()
    assert got.kind_shifts["service"] > 0
    assert got.shift("service", "drying") > got.shift("service", "painting")

    estimate = Estimate(
        position=1,
        p_covered=1,
        median=50,
        sigma=0.2,
        kind="service",
        trade="drying",
    )
    assert got.apply(estimate).median > estimate.median


def test_old_log_without_trade_uses_kind_shift(tmp_path, monkeypatch):
    games = tmp_path / "games.jsonl"
    old = item(50, 100, None)
    old.pop("trade")
    games.write_text("\n".join(json.dumps({"items": [old]}) for _ in range(5)) + "\n")
    monkeypatch.setattr(calibrate, "GAMES", games)
    got = calibrate.calibration()
    assert got.shift("service", "unknown") > 0


def test_sigma_floor_is_capped(tmp_path, monkeypatch):
    games = tmp_path / "games.jsonl"
    games.write_text(
        "\n".join(
            json.dumps({"items": [item(1, 1000, None, trade=f"trade-{index}")]})
            for index in range(5)
        )
        + "\n"
    )
    monkeypatch.setattr(calibrate, "GAMES", games)
    assert calibrate.calibration().sigma_floor <= calibrate.MAX_SIGMA_FLOOR
