import pytest

from c2f.models import Estimate, ValueScenario
from c2f.strategy_backtest import (
    actual_guard_gain,
    reviewer_cost,
    scenario_decide,
    scenario_estimates,
)


def incoming(charge: float, verdict: str) -> dict:
    return {"a": charge, "verdict": verdict}


def test_tail_guard_rejects_large_fraud_without_rejecting_stated_values():
    risky = {
        "b": 10000.0,
        "stated_value": None,
        "incoming": [incoming(4000.0, "fraud"), incoming(2500.0, "fair")],
    }
    stated = {
        "b": 10000.0,
        "stated_value": 10000.0,
        "incoming": [incoming(4000.0, "fraud")],
    }
    history = [{"items": [risky, stated]}]
    assert actual_guard_gain(history, 3000.0) == 4000.0
    assert reviewer_cost(risky, 3000.0) == 2500.0


def test_scenario_replay_weights_model_families_not_duplicate_calls():
    def voice(model: str, probability: float, median: float) -> dict:
        return {
            "model": model,
            "items": [
                {
                    "position": 1,
                    "p_covered": probability,
                    "price_p10": median,
                    "price_median": median,
                    "price_p90": median,
                    "kind": "service",
                    "trade": "",
                }
            ],
        }

    run = {
        "assessment_raw": [
            voice("gemini", 1.0, 100.0),
            voice("gemini", 1.0, 100.0),
            voice("gemini", 1.0, 100.0),
            voice("luna", 0.0, 1000.0),
        ]
    }
    estimate = scenario_estimates(run)[1]
    assert estimate.p_covered == 0.5
    assert sum(s.probability for s in estimate.scenarios if s.value == 100.0) == pytest.approx(0.5)
    assert sum(s.probability for s in estimate.scenarios if s.value == 1000.0) == pytest.approx(0.5)


def test_scenario_pricing_stays_isolated_from_the_production_charge_rule():
    estimate = Estimate(
        position=1,
        p_covered=1.0,
        median=300.0,
        sigma=0.5,
        scenarios=[
            ValueScenario(value=100.0, probability=0.2),
            ValueScenario(value=300.0, probability=0.6),
            ValueScenario(value=1000.0, probability=0.2),
        ],
    )
    submission = scenario_decide([estimate], 0.22, guarded=False)[0]
    assert 100.0 <= submission.charge <= 300.0
    assert submission.limit == 300.0
