"""The per-item submission log written on every real submit."""

from pathlib import Path

from c2f import eval_ingest
from c2f.eval_ingest import ItemStore, record_submission, summarize_pricing
from c2f.models import Estimate, LineItem, Submission


def test_items_path_is_under_tracked_state_eval():
    """state/eval is tracked so the log travels between machines; out/ is gitignored scratch."""
    assert eval_ingest.OUT == Path("state/eval")
    assert eval_ingest.ITEMS_PATH == eval_ingest.OUT / "items.csv"


def test_record_is_an_upsert(tmp_path):
    """PUT /submissions overwrites, and so must the log: a resubmitted item keeps one row."""
    items = [LineItem(position=1, description="Wand streichen", quantity=10, unit="m2")]
    priced = [Estimate(position=1, p_covered=0.9, median=150.0, sigma=0.3, trade="maler")]
    path = tmp_path / "items.csv"
    record_submission(5, items, priced, [Submission(position=1, charge=145.0, limit=160.0)], path)
    record_submission(5, items, priced, [Submission(position=1, charge=200.0, limit=210.0)], path)
    store = ItemStore(path)
    assert store.get("5", 1).our_a == 200.0
    assert len(path.read_text().strip().splitlines()) == 2  # header plus one row


def test_record_submission_writes_bucket_id_and_our_a_b(tmp_path):
    items = [
        LineItem(position=1, description="Wand streichen", quantity=10, unit="m2"),
        LineItem(position=2, description="Anfahrt", quantity=1, unit="psch"),
    ]
    priced = [
        Estimate(position=1, p_covered=0.9, median=150.0, sigma=0.3, kind="service", trade="maler"),
        Estimate(
            position=2, p_covered=0.2, median=40.0, sigma=0.4, kind="service", trade="allgemein"
        ),
    ]
    subs = [
        Submission(position=1, charge=145.0, limit=160.0),
        Submission(position=2, charge=0.0, limit=0.0),
    ]
    items_path = tmp_path / "items.csv"

    record_submission(5, items, priced, subs, items_path=items_path)

    store = ItemStore(items_path)
    row1 = store.get("5", 1)
    assert row1.bucket_id == "maler"
    assert row1.our_a == 145.0
    assert row1.our_b == 160.0
    assert row1.features["description"] == "Wand streichen"
    row2 = store.get("5", 2)
    assert row2.bucket_id == "allgemein"
    assert row2.our_a == 0.0


def test_summarize_pricing_flags_high_charge_and_bad_limit(capsys):
    record = {
        "game_id": 3,
        "items": [
            {
                "position": 1,
                "description": "fair charge, accepted fine",
                "a": 100.0,
                "b": 120.0,
                "verdict": "fair",
                "penalty_cost": 0.0,
                "wrong_accept_cost": 0.0,
            },
            {
                "position": 2,
                "description": "we overcharged",
                "a": 500.0,
                "b": 550.0,
                "verdict": "fraud",
                "penalty_cost": 0.0,
                "wrong_accept_cost": 0.0,
            },
            {
                "position": 3,
                "description": "our b too strict, wrongly rejected a fair charge",
                "a": 80.0,
                "b": 90.0,
                "verdict": "fair",
                "penalty_cost": 25.0,
                "wrong_accept_cost": 0.0,
            },
            {
                "position": 4,
                "description": "didn't price this one",
                "a": 0.0,
                "b": 0.0,
                "verdict": "zero",
                "penalty_cost": 0.0,
                "wrong_accept_cost": 0.0,
            },
            {
                # fraud charge nobody paid and no run log to recover it from: review.py
                # leaves a as None here, which used to crash the format string
                "position": 5,
                "description": "unpaid fraud, charge unknown",
                "a": None,
                "b": None,
                "verdict": "fraud",
                "penalty_cost": 0.0,
                "wrong_accept_cost": 0.0,
            },
        ],
    }

    summarize_pricing(record)

    out = capsys.readouterr().out
    assert "game 3" in out
    assert "4 priced items" in out  # position 4 (verdict=zero) excluded
    assert "pos  1" in out and "OK (fair)" in out
    assert "pos  2" in out and "TOO HIGH (fraud)" in out
    assert "pos  3" in out and "too low, cost 25" in out
    assert "pos  4" not in out
    assert "pos  5" in out and "a=?" in out  # unknown charge renders, doesn't crash
