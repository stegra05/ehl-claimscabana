from c2f import adaptive_filter, pricing
from c2f.models import Estimate, Submission


def test_ceiling_adapts_to_item_value_and_coverage():
    baseline = Submission(position=1, charge=100, limit=100)
    certain = Estimate(position=1, p_covered=1, median=100, sigma=0.2)
    doubtful = certain.model_copy(update={"p_covered": 0.7})
    expensive = certain.model_copy(update={"median": 1000})

    assert 100 < adaptive_filter.ceiling(baseline, certain) < 120
    assert adaptive_filter.ceiling(baseline, doubtful) < adaptive_filter.ceiling(baseline, certain)
    assert adaptive_filter.ceiling(baseline, expensive) > adaptive_filter.ceiling(baseline, certain)


def test_repeated_fair_trade_evidence_can_raise_the_absolute_fallback():
    baseline = Submission(position=1, charge=10000, limit=3000)
    estimate = Estimate(position=1, p_covered=1, median=10000, sigma=0.2, trade="kfz")
    history = [
        {
            "game_id": game_id,
            "items": [
                {
                    "trade": "kfz",
                    "median": 10000,
                    "incoming": [
                        {"a": 7000, "verdict": "fair"},
                        {"a": 9000, "verdict": "fair"},
                    ],
                }
            ],
        }
        for game_id in [1, 2]
    ]

    assert adaptive_filter.learned_outer_ceiling(estimate, history) == 9000
    assert adaptive_filter.ceiling(baseline, estimate, history) > pricing.MAX_UNSTATED_LIMIT


def test_fraud_heavy_trade_keeps_the_absolute_fallback():
    estimate = Estimate(position=1, p_covered=1, median=10000, sigma=0.2, trade="kfz")
    history = [
        {
            "game_id": game_id,
            "items": [
                {
                    "trade": "kfz",
                    "median": 10000,
                    "incoming": [
                        {"a": 7000, "verdict": "fair"},
                        {"a": 6000, "verdict": "fraud"},
                        {"a": 8000, "verdict": "fraud"},
                    ],
                }
            ],
        }
        for game_id in [1, 2]
    ]

    assert adaptive_filter.learned_outer_ceiling(estimate, history) == pricing.MAX_UNSTATED_LIMIT


def test_uplift_requires_both_absolute_and_relative_replay_support():
    baseline = Submission(position=1, charge=100, limit=100)
    candidate = baseline.model_copy(update={"limit": 120})
    estimate = Estimate(position=1, p_covered=1, median=100, sigma=0.2, trade="kfz")
    fair_history = [
        {
            "game_id": game_id,
            "items": [
                {
                    "trade": "kfz",
                    "median": 100,
                    "incoming": [{"a": 110, "verdict": "fair"}],
                }
            ],
        }
        for game_id in [1, 2]
    ]
    fraud_history = [
        {
            "game_id": game_id,
            "items": [
                {
                    "trade": "kfz",
                    "median": 100,
                    "incoming": [{"a": 110, "verdict": "fraud"}],
                }
            ],
        }
        for game_id in [1, 2]
    ]

    assert adaptive_filter.supported_uplift(baseline, candidate, estimate, fair_history)
    assert not adaptive_filter.supported_uplift(baseline, candidate, estimate, fraud_history)
    assert not adaptive_filter.supported_uplift(baseline, candidate, estimate, fair_history[:1])


def test_hard_invariants_override_any_candidate():
    baseline = [
        Submission(position=1, charge=100, limit=100),
        Submission(position=2, charge=200, limit=0),
        Submission(position=3, charge=420, limit=420),
    ]
    candidate = [
        Submission(position=1, charge=9999, limit=9999),
        Submission(position=2, charge=9999, limit=9999),
        Submission(position=3, charge=9999, limit=9999),
        Submission(position=4, charge=9999, limit=9999),
    ]
    estimates = [
        Estimate(position=1, p_covered=1, median=5000, sigma=0.2),
        Estimate(position=2, p_covered=0.5, median=200, sigma=0.2),
        Estimate(position=3, p_covered=1, median=420, sigma=0.2, stated_value=420),
    ]

    result = adaptive_filter.apply(baseline, candidate, estimates)

    assert [submission.position for submission in result] == [1, 2, 3]
    assert [submission.charge for submission in result] == [100, 200, 420]
    assert [submission.limit for submission in result] == [100, 0, 420]


def test_missing_or_duplicate_plugin_output_fails_closed():
    baseline = [
        Submission(position=1, charge=100, limit=100),
        Submission(position=2, charge=200, limit=200),
    ]
    duplicate = [
        Submission(position=1, charge=999, limit=999),
        Submission(position=1, charge=999, limit=999),
    ]
    estimates = [Estimate(position=1, p_covered=1, median=100, sigma=0.2)]

    result = adaptive_filter.apply(baseline, duplicate, estimates)

    assert result[0] == baseline[0]
    assert result[1].charge == baseline[1].charge
    assert result[1].limit == 0
