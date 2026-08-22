from c2f.policy_lab import gate, load_history


def test_gate_promotes_only_consistent_positive_out_of_sample_gain():
    promoted = gate([120, 100, 80, 110, 90], 50, [1000] * 5)
    assert promoted.promoted
    assert promoted.lower_confidence_gain > 0

    noisy = gate([500, -600, 500, -600, 500], 50, [1000] * 5)
    assert not noisy.promoted


def test_gate_requires_enough_games_and_items():
    assert gate([100, 100, 100], 100, [1000] * 3).reason == "insufficient_history"
    assert gate([100, 100, 100, 100], 4, [1000] * 4).reason == "insufficient_history"


def test_history_loader_ignores_corrupt_and_empty_records(tmp_path):
    path = tmp_path / "games.jsonl"
    path.write_text(
        '{"game_id": 2, "items": [{"position": 1}]}\n'
        "not json\n"
        '{"game_id": 1, "items": [{"position": 1}]}\n'
        '{"game_id": 3, "items": []}\n'
    )
    assert [game["game_id"] for game in load_history(path)] == [1, 2]
