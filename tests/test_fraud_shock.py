from c2f.fraud_shock import (
    BASE_ACCEPTANCE_LIMIT,
    SHOCK_ACCEPTANCE_LIMIT,
    apply,
    counterfactual,
    fit,
)
from c2f.models import Submission


def game(penalty: float, wrong: float) -> dict:
    return {
        "items": [
            {
                "penalty_cost": penalty,
                "wrong_accept_cost": wrong,
            }
        ]
    }


def test_shock_requires_large_and_strongly_fraud_dominated_loss():
    assert fit([]).reason == "no_history"
    assert not fit([game(0, 2999)]).active
    assert not fit([game(1000, 4000)]).active

    shock = fit([game(358.46, 4517.21)])
    assert shock.active
    assert shock.acceptance_limit == SHOCK_ACCEPTANCE_LIMIT
    assert shock.reason == "fraud_shock"
    assert shock.fraud_to_penalty_ratio > 12


def test_shock_uses_only_latest_completed_game():
    assert not fit([game(0, 10000), game(1000, 0)]).active
    assert fit([game(1000, 0), game(0, 10000)]).active


def test_brake_caps_only_large_limits_and_never_changes_charges():
    baseline = [
        Submission(position=1, charge=12000, limit=12120),
        Submission(position=2, charge=2500, limit=2500),
        Submission(position=3, charge=175, limit=0),
    ]

    candidate = apply(baseline, [game(358.46, 4517.21)])

    assert [row.charge for row in candidate] == [row.charge for row in baseline]
    assert [row.limit for row in candidate] == [SHOCK_ACCEPTANCE_LIMIT, 2500, 0]


def test_steady_envelope_caps_only_extreme_exposure_without_signal():
    baseline = [
        Submission(position=1, charge=12000, limit=12120),
        Submission(position=2, charge=4000, limit=4000),
    ]
    candidate = apply(baseline, [game(5000, 1000)])
    assert [row.limit for row in candidate] == [BASE_ACCEPTANCE_LIMIT, 4000]


def test_counterfactual_reports_both_error_types():
    reviewed = {
        "items": [
            {
                "incoming": [
                    {"a": 12000, "verdict": "fraud", "accepted": True},
                    {"a": 4320, "verdict": "fraud", "accepted": True},
                    {"a": 4000, "verdict": "fair", "accepted": True},
                    {"a": 2500, "verdict": "fraud", "accepted": True},
                    {"a": 9000, "verdict": "fraud", "accepted": False},
                ]
            }
        ]
    }

    metrics = counterfactual(reviewed, SHOCK_ACCEPTANCE_LIMIT)

    assert metrics.prevented_wrong_accept_cost == 16320
    assert metrics.added_rejection_penalty == 2000
    assert metrics.net_gain == 14320
