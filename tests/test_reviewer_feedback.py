from c2f.models import Estimate, Submission
from c2f.reviewer_feedback import apply, fit, loss_scale, signalling_trades


def game(penalty: float, wrong: float) -> dict:
    return {
        "items": [
            {
                "trade": "trocknung",
                "penalty_cost": penalty,
                "wrong_accept_cost": wrong,
            },
            {"trade": "trocknung", "penalty_cost": 0, "wrong_accept_cost": 0},
            {"trade": "trocknung", "penalty_cost": 0, "wrong_accept_cost": 0},
        ]
    }


def test_feedback_activates_only_when_rejections_dominate():
    assert fit([]).uplift == 1
    assert fit([game(2000, 500), game(1000, 2000)]).uplift == 1
    assert fit([game(2000, 500)]).reason == "awaiting_confirmation"
    assert 1 < fit([game(2000, 500), game(3000, 500)]).uplift < 2
    assert 1 < fit([game(200, 0), game(200, 0)]).uplift < 2


def test_materiality_scale_follows_the_game_prices():
    small = game(20, 0)
    small["items"][0]["incoming"] = [{"a": 10}, {"a": 20}, {"a": 30}]
    large = game(2000, 0)
    large["items"][0]["incoming"] = [{"a": 1000}, {"a": 2000}, {"a": 3000}]
    assert loss_scale(small) == 20
    assert loss_scale(large) == 2000


def test_plugin_changes_only_limits_with_strong_coverage():
    baseline = [
        Submission(position=1, charge=100, limit=250),
        Submission(position=2, charge=175, limit=0),
        Submission(position=3, charge=100, limit=80),
    ]
    estimates = [
        Estimate(position=1, p_covered=1, median=100, sigma=0.2, trade="trocknung"),
        Estimate(position=2, p_covered=0, median=100, sigma=0.2),
        Estimate(position=3, p_covered=2 / 3, median=100, sigma=0.2),
    ]
    changed = apply(baseline, estimates, [game(4000, 1000), game(4000, 1000)])

    assert changed[0].charge == baseline[0].charge
    assert changed[0].limit == 325
    assert changed[1] == baseline[1]
    assert changed[2] == baseline[2]


def test_plugin_scales_tiny_and_large_items_by_the_same_evidence():
    baseline = [
        Submission(position=1, charge=20, limit=20),
        Submission(position=2, charge=1000, limit=1000),
    ]
    estimates = [
        Estimate(position=1, p_covered=1, median=20, sigma=0.2, trade="trocknung"),
        Estimate(position=2, p_covered=1, median=1000, sigma=0.2, trade="trocknung"),
    ]
    history = [game(4000, 1000), game(4000, 1000)]
    changed = apply(baseline, estimates, history)
    assert changed[0].limit == 26
    assert changed[1].limit == 1300


def test_plugin_uses_only_tiny_scout_uplift_without_same_trade_signal():
    baseline = [Submission(position=1, charge=100, limit=250)]
    estimate = [Estimate(position=1, p_covered=1, median=100, sigma=0.2, trade="bodenleger")]
    history = [game(4000, 1000), game(4000, 1000)]
    assert apply(baseline, estimate, history)[0].limit == 257.5


def test_scout_responds_after_one_rejection_dominated_game_but_not_fraud():
    assert fit([game(2000, 500)]).scout
    assert not fit([game(500, 2000)]).scout

    baseline = [Submission(position=1, charge=100, limit=250)]
    estimate = [Estimate(position=1, p_covered=1, median=100, sigma=0.2)]
    assert apply(baseline, estimate, [game(2000, 500)])[0].limit == 257.5
    assert apply(baseline, estimate, [game(500, 2000)]) == baseline


def test_trade_gate_matches_a_raw_label_against_the_normalised_history():
    """`wertsachen` buckets as `wertsachen_kunst`; an unbucketed label earns no signal."""
    history = [
        {
            "items": [
                {"trade": "wertsachen", "penalty_cost": 4000, "wrong_accept_cost": 1000},
                {"trade": "wertsachen", "penalty_cost": 0, "wrong_accept_cost": 0},
                {"trade": "wertsachen", "penalty_cost": 0, "wrong_accept_cost": 0},
            ]
        }
    ] * 2
    assert signalling_trades(history) == {"wertsachen_kunst"}

    baseline = [Submission(position=1, charge=100, limit=250)]
    raw = [Estimate(position=1, p_covered=1, median=100, sigma=0.2, trade="wertsachen")]
    assert apply(baseline, raw, history)[0].limit == 325.0

    # `elektro` is outside the trade vocabulary, so it drops to the 3% scout, not the response.
    unbucketed = [Estimate(position=1, p_covered=1, median=100, sigma=0.2, trade="elektro")]
    assert apply(baseline, unbucketed, history)[0].limit == 257.5
