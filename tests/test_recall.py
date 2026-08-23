import json

from c2f import recall
from c2f.models import LineItem

GAMES = [
    {
        "game_id": 25,
        "items": [
            {
                "position": 1,
                "description": "Room dryer unit",
                "quantity": 1.0,
                "unit": "pcs",
                "t_lo": 408.0,
                "t_hi": 524.0,
            },
            {
                "position": 2,
                "description": "Drying fan",
                "quantity": 3.0,
                "unit": "pcs",
                "t_lo": 45.0,
                "t_hi": None,
            },
        ],
    },
    {
        "game_id": 35,
        "items": [
            {
                "position": 1,
                "description": "Room dryer unit",
                "quantity": 1.0,
                "unit": "pcs",
                "t_lo": 359.0,
                "t_hi": None,
            },
            {
                "position": 2,
                "description": "Preventive mould treatment",
                "quantity": 1.0,
                "unit": "pcs",
                "t_lo": 0.0,
                "t_hi": 88.0,
            },
            {
                "position": 3,
                "description": "Nobody ever charged this",
                "quantity": 1.0,
                "unit": "pcs",
                "t_lo": 0.0,
                "t_hi": None,
            },
        ],
    },
]


def use_games(tmp_path, monkeypatch, games=GAMES):
    log = tmp_path / "games.jsonl"
    log.write_text("\n".join(json.dumps(g) for g in games))
    monkeypatch.setattr(recall, "games_path", lambda: log)


def item(description, quantity=1.0, unit="pcs", position=1):
    return LineItem(position=position, description=description, quantity=quantity, unit=unit)


def test_corpus_skips_items_without_any_verdict(tmp_path, monkeypatch):
    use_games(tmp_path, monkeypatch)
    descriptions = [v.description for v in recall.corpus()]
    assert "Nobody ever charged this" not in descriptions
    assert descriptions.count("Room dryer unit") == 2


def test_only_earlier_games_are_retrieved(tmp_path, monkeypatch):
    use_games(tmp_path, monkeypatch)
    found = recall.evidence([item("Room dryer unit")], before=30)
    assert len(found[1]) == 1
    assert "game 25" in found[1][0]
    assert recall.evidence([item("Room dryer unit")], before=25) == {}


def test_most_similar_and_most_recent_first(tmp_path, monkeypatch):
    use_games(tmp_path, monkeypatch)
    lines = recall.evidence([item("Room dryer unit")], before=40)[1]
    assert lines[0].startswith('- "Room dryer unit" (1 pcs, game 35)')
    assert "the expert paid 359 EUR" in lines[0]
    assert "rejected 524 EUR as excessive" in lines[1]


def test_a_weak_word_overlap_is_not_shown(tmp_path, monkeypatch):
    use_games(tmp_path, monkeypatch)
    assert recall.evidence([item("Repaint the damaged hallway ceiling")], before=40) == {}


def test_digits_do_not_block_a_match(tmp_path, monkeypatch):
    use_games(tmp_path, monkeypatch)
    assert recall.evidence([item("Room dryer unit 30 m2")], before=40)


def test_amounts_scale_to_this_invoice_quantity(tmp_path, monkeypatch):
    use_games(tmp_path, monkeypatch)
    line = recall.evidence([item("Drying fan", quantity=6.0)], before=40)[1][0]
    assert "the expert paid 45 EUR" in line
    assert "paid amount scales to 90 EUR" in line


def test_paid_and_rejected_bounds_both_scale(tmp_path, monkeypatch):
    use_games(tmp_path, monkeypatch)
    lines = recall.evidence([item("Room dryer unit", quantity=2.0)], before=40)[1]
    older = next(line for line in lines if "game 25" in line)
    assert "paid amount scales to 816 EUR" in older
    assert "rejected amount to 1048 EUR" in older


def test_amounts_do_not_scale_across_different_units(tmp_path, monkeypatch):
    use_games(
        tmp_path,
        monkeypatch,
        [
            {
                "game_id": 12,
                "items": [
                    {
                        "position": 1,
                        "description": "Replace skirting boards",
                        "quantity": 1.0,
                        "unit": "pcs",
                        "kind": "service",
                        "t_lo": 119.2,
                        "t_hi": 150.0,
                    }
                ],
            }
        ],
    )
    line = recall.evidence(
        [item("Replace skirting boards", quantity=25.0, unit="linear m")], before=18
    )[1][0]
    assert "unit differs" in line
    assert "2980" not in line


def test_an_unpaid_line_is_marked(tmp_path, monkeypatch):
    use_games(tmp_path, monkeypatch)
    line = recall.evidence([item("Preventive mould treatment")], before=40)[1][0]
    assert "no fair charge was observed" in line
    assert "threshold was below 88 EUR" in line
    assert "not covered" not in line


def test_block_groups_by_position_and_is_empty_without_hits(tmp_path, monkeypatch):
    use_games(tmp_path, monkeypatch)
    items = [item("Room dryer unit", position=4), item("Unrelated glazing work", position=5)]
    text = recall.block(items, before=40)
    assert 'POSITION 4 "Room dryer unit"' in text
    assert "POSITION 5" not in text
    assert "Coverage does not carry across claims" in text
    assert recall.block([item("Unrelated glazing work")], before=40) == ""


def test_no_game_log_yields_no_evidence(tmp_path, monkeypatch):
    monkeypatch.setattr(recall, "games_path", lambda: tmp_path / "missing.jsonl")
    assert recall.block([item("Room dryer unit")]) == ""
