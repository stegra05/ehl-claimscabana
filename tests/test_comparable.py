import json
import math

from c2f import comparable
from c2f.calibrate import Calibration
from c2f.models import Estimate, LineItem


def write_games(path):
    games = [
        {
            "game_id": 1,
            "items": [
                {
                    "position": 2,
                    "description": "Skilled worker hours",
                    "quantity": 2,
                    "unit": "hrs",
                    "t_lo": 180,
                    "t_hi": 220,
                    "stated_value": None,
                    "cap": None,
                },
                {
                    "position": 3,
                    "description": "Skilled worker hour",
                    "quantity": 2,
                    "unit": "hrs",
                    "t_lo": 900,
                    "t_hi": 1000,
                    "stated_value": None,
                    "cap": None,
                },
            ],
        },
        {
            "game_id": 4,
            "items": [
                {
                    "position": 1,
                    "description": "Skilled worker hours",
                    "quantity": 1,
                    "unit": "h",
                    "t_lo": 500,
                    "t_hi": 600,
                    "stated_value": None,
                    "cap": None,
                }
            ],
        },
    ]
    path.write_text("\n".join(json.dumps(game) for game in games))


def test_support_uses_only_earlier_exact_comparables(tmp_path, monkeypatch):
    history = tmp_path / "games.jsonl"
    write_games(history)
    monkeypatch.setattr(comparable, "games_path", lambda: history)
    item = LineItem(
        position=1,
        description="Skilled worker hours",
        quantity=3,
        unit="hours",
    )

    result = comparable.support_price(600, item, before_game=4)

    expected = math.sqrt(180 * 220) / 2 * 3
    assert result.eligible and result.count == 1
    assert result.candidate_median == round(expected, 2)
    assert result.sources == ("game 1 pos 2",)
    assert 0 < abs(result.supported_median - 600) < abs(result.candidate_median - 600)


def test_support_rejects_near_text_match(tmp_path, monkeypatch):
    history = tmp_path / "games.jsonl"
    write_games(history)
    monkeypatch.setattr(comparable, "games_path", lambda: history)
    item = LineItem(position=1, description="Skilled worker hour", quantity=3, unit="hours")

    result = comparable.support_price(600, item, before_game=1)

    assert not result.eligible
    assert result.reason == "no exact prior comparable"


def test_calibration_logs_comparable_without_changing_live_median(tmp_path, monkeypatch):
    history = tmp_path / "games.jsonl"
    write_games(history)
    monkeypatch.setattr(comparable, "games_path", lambda: history)
    item = LineItem(position=1, description="Skilled worker hours", quantity=3, unit="h")
    estimate = Estimate(position=1, p_covered=1, median=600, sigma=0.2)

    priced = Calibration(comparable_before_game=4).apply(estimate, item)

    assert priced.median == 600
    assert priced.comparable_eligible
    assert priced.comparable_supported_median != priced.median
