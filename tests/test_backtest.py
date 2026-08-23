"""The settlement harness the pricing constants come from.

Its arithmetic and its two anti-leak rules have to hold, otherwise every constant it justifies
is unjustified.
"""

import json

import pytest

from c2f import accept, backtest, pricing
from c2f.assess import ASSESSMENT_VERSION
from c2f.models import Estimate


def make(t_lo=100.0, t_hi=200.0, incoming=(), opponents=16, median=100.0):
    return backtest.Item(
        game=1,
        position=1,
        opponents=opponents,
        description="",
        unit="stk",
        quantity=1.0,
        estimate=Estimate(position=1, p_covered=1.0, median=median, sigma=0.3),
        t_lo=t_lo,
        t_hi=t_hi,
        incoming=list(incoming),
        submitted=(0.0, 0.0),
    )


NO_PAYERS = accept.Field(0.0, 0.0, 1.0)


def test_a_charge_under_the_proven_fair_value_is_paid_by_everyone():
    assert backtest.income(100.0, make(), NO_PAYERS) == pytest.approx(1600.0)


def test_a_charge_over_the_proven_fraud_bound_is_worth_only_what_the_field_pays():
    item = make()
    assert backtest.income(200.0, item, NO_PAYERS) == 0.0
    generous = accept.Field(q=0.5, bias=10.0, sd=0.1)  # everyone pays anything
    assert backtest.income(200.0, item, generous) == pytest.approx(0.5 * 16 * 200.0)


def test_probability_falls_log_linearly_between_the_bounds():
    assert backtest.p_fair(1000.0, make(t_lo=100.0, t_hi=10000.0)) == pytest.approx(0.5)


def test_an_item_nobody_was_ever_paid_for_is_settled_as_uncovered():
    """Otherwise a coverage failure looks like a price the field simply never tested."""
    assert backtest.p_fair(50.0, make(t_lo=0.0, t_hi=None)) == 0.0


def test_an_unbounded_item_is_closed_at_the_measured_ratio():
    """Leaving it open credits half the income at any charge, which is how a sweep learns to
    charge a million (docs/decisions.md, decision 23)."""
    item = make(t_lo=100.0, t_hi=None)
    assert item.bracket[1] == pytest.approx(100.0 * backtest.HI_RATIO)
    assert backtest.income(1e6, item, NO_PAYERS) == 0.0


def test_cost_charges_the_penalty_only_for_rejecting_a_fair_charge():
    item = make(incoming=[(100.0, "fair"), (300.0, "fraud")])
    assert backtest.cost(1000.0, item) == pytest.approx(400.0)  # both accepted
    assert backtest.cost(150.0, item) == pytest.approx(100.0)  # fraud rightly rejected
    assert backtest.cost(0.0, item) == pytest.approx(150.0)  # fair wrongly rejected: 1.5x


def test_bounds_ignore_our_own_charge(tmp_path, monkeypatch):
    """A policy that raises `a` must not raise the yardstick it is measured against."""
    record = {
        "game_id": 1,
        "team": "us",
        "n_opp": 16,
        "teams": {
            "us": {"items": {"1": {"a": 900.0, "verdict": "fair", "accepted_by": []}}},
            "them": {"items": {"1": {"a": 100.0, "verdict": "fair", "accepted_by": []}}},
            "greedy": {"items": {"1": {"a": 400.0, "verdict": "fraud", "accepted_by": []}}},
        },
        "items": [
            {
                "position": 1,
                "description": "",
                "unit": "stk",
                "quantity": 1.0,
                "a": 900.0,
                "b": 0.0,
                "median": 300.0,
                "sigma": 0.3,
                "p_covered": 1.0,
                "kind": "service",
                "stated_value": None,
                "cap_kind": "per_item_sublimit",
                "cap": 3000.0,
                "t_lo": 900.0,  # what review.py recorded, our own charge included
                "t_hi": 400.0,
                "incoming": [],
            }
        ],
    }
    path = tmp_path / "games.jsonl"
    path.write_text(json.dumps(record) + "\n")
    monkeypatch.setattr(accept, "games_path", lambda: path)
    item = backtest.load()[0]
    assert item.t_lo == 100.0  # ours dropped
    assert item.t_hi == 400.0
    assert backtest.p_fair(900.0, item) == 0.0  # and our charge is no longer scored as fair
    assert item.estimate.cap_kind == "per_item_sublimit" and item.estimate.cap == 3000.0


def test_the_shipped_policy_beats_what_we_actually_submitted():
    """The regression that matters, walked forward over every reviewed game."""
    rows = backtest.load()
    assert backtest.evaluate(rows)["net"] > backtest.replay(rows)["net"]


@pytest.mark.parametrize(
    ("constant", "alternatives"),
    [
        ("UNCOVERED_CHARGE_MULT", (0.6, 0.75, 0.9, 1.25, 1.5)),
        ("COVERED_CHARGE_MULT", (0.85, 0.90, 0.95, 1.05, 1.10)),
    ],
)
def test_no_charge_multiple_is_materially_better(monkeypatch, constant, alternatives):
    """Select live constants only from outcomes produced by the current assessment prompt."""
    rows = backtest.load(assessment_version=ASSESSMENT_VERSION)
    if not rows:
        pytest.skip("no reviewed games from the current assessment prompt")
    best = backtest.evaluate(rows, assessment_version=ASSESSMENT_VERSION)["net"]
    for value in alternatives:
        monkeypatch.setattr(pricing, constant, value)
        candidate = backtest.evaluate(rows, assessment_version=ASSESSMENT_VERSION)["net"]
        assert candidate < best + 5000, f"{constant}={value} gains {candidate - best:.0f} EUR"
