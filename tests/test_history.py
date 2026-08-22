import json

from c2f import history


def write(path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(record) + "\n" for record in records))


def test_live_history_appears_after_first_read_and_keeps_committed_prefix(tmp_path):
    committed = tmp_path / "data" / "games.jsonl"
    live = tmp_path / "out" / "games.jsonl"
    write(committed, [{"game_id": 1, "items": []}, {"game_id": 2, "value": "old"}])

    assert [game["game_id"] for game in history.reviewed_games(committed, live)] == [1, 2]

    write(live, [{"game_id": 2, "value": "live"}, {"game_id": 3, "items": []}])
    games = history.reviewed_games(committed, live)
    assert [game["game_id"] for game in games] == [1, 2, 3]
    assert games[1]["value"] == "live"


def test_history_reader_can_be_resilient_or_strict(tmp_path):
    path = tmp_path / "games.jsonl"
    path.write_text('{"game_id": 1}\nnot json\n')
    assert [game["game_id"] for game in history.read_jsonl(path)] == [1]
    try:
        history.read_jsonl(path, strict=True)
    except history.HistoryError as error:
        assert "invalid JSONL game record" in str(error)
    else:
        raise AssertionError("strict history reader accepted invalid JSON")
    state = history.snapshot(path, tmp_path / "missing.jsonl")
    assert state["sources"][0]["valid_records"] == 1
    assert state["sources"][0]["invalid_lines"] == [2]
