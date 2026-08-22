from c2f.models import Submission
from c2f.policy_lab import _p_fair, gate, load_history, safety_envelope


def test_gate_promotes_only_consistent_positive_out_of_sample_gain():
    promoted = gate([120, 100, 80, 110, 90], 50, [1000] * 5)
    assert promoted.promoted
    assert promoted.lower_confidence_gain > 0
    assert promoted.activations == 5

    noisy = gate([500, -600, 500, -600, 500], 50, [1000] * 5)
    assert not noisy.promoted


def test_gate_requires_enough_games_and_items():
    assert gate([100, 100, 100], 100, [1000] * 3).reason == "insufficient_history"
    assert gate([100, 100, 100, 100], 4, [1000] * 4).reason == "insufficient_history"


def test_gate_does_not_promote_a_sparse_plugin_from_one_win():
    result = gate(
        [0, 0, 500, 0, 0],
        50,
        [1000] * 5,
        [False, False, True, False, False],
    )
    assert not result.promoted
    assert result.activations == 1
    assert result.activation_win_rate == 1
    assert result.reason == "insufficient_activations"


def test_history_loader_ignores_corrupt_and_empty_records(tmp_path):
    path = tmp_path / "games.jsonl"
    path.write_text(
        '{"game_id": 2, "items": [{"position": 1}]}\n'
        "not json\n"
        '{"game_id": 1, "items": [{"position": 1}]}\n'
        '{"game_id": 3, "items": []}\n'
    )
    assert [game["game_id"] for game in load_history(path)] == [1, 2]


def test_interval_score_credits_only_proven_fair_charge():
    item = {"t_lo": 100, "t_hi": 200}
    assert _p_fair(item, 100) == 1
    assert _p_fair(item, 101) == 0


def test_safety_envelope_caps_inflation_and_new_exposure():
    baseline = [
        Submission(position=1, charge=100, limit=80),
        Submission(position=2, charge=0, limit=0),
    ]
    candidate = [
        Submission(position=1, charge=300, limit=300),
        Submission(position=2, charge=50, limit=50),
    ]

    safe = safety_envelope(baseline, candidate)
    assert safe[0] == Submission(position=1, charge=110, limit=80)
    assert safe[1] == Submission(position=2, charge=0, limit=0)
