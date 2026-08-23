import json

from c2f import review as review_mod
from c2f.assess import ASSESSMENT_VERSION
from c2f.review import charges


def row(issuer, reviewer, p, amount, accepted):
    return {
        "issuer": issuer,
        "reviewer": reviewer,
        "line_item_index": p,
        "amount": amount,
        "accepted": accepted,
    }


def test_verdicts_from_paid_amounts():
    rows = [
        row("us", "zero", 1, 50.0, False),  # rejected but paid: fair
        row("us", "sloppy", 1, 50.0, True),
        row("us", "zero", 2, 0.0, False),  # rejected, unpaid: fraud, charge seen via sloppy
        row("us", "sloppy", 2, 80.0, True),  # accepted fraud exposes the capped payment
        row("us", "zero", 3, 0.0, False),  # fraud nobody paid: charge unknown
        row("us", "sloppy", 3, 0.0, False),
        row("us", "zero", 4, 0.0, True),  # charged 0
        row("us", "sloppy", 4, 0.0, True),
        row("them", "us", 1, 70.0, False),
    ]
    out = charges(rows, "us")
    assert out[1] == {
        "a": 50.0,
        "paid": 50.0,
        "verdict": "fair",
        "accepted_by": ["sloppy"],
    }
    assert out[2] == {
        "a": 80.0,
        "paid": 80.0,
        "verdict": "fraud",
        "accepted_by": ["sloppy"],
    }
    assert out[3] == {"a": None, "paid": 0.0, "verdict": "fraud", "accepted_by": []}
    assert out[4]["verdict"] == "zero"
    assert "them" not in {r for r in out}


def test_review_keeps_our_charge_separate_from_capped_payment(tmp_path, monkeypatch):
    runs = tmp_path / "runs.jsonl"
    runs.write_text(
        json.dumps(
            {
                "game_id": 28,
                "assessment_version": ASSESSMENT_VERSION,
                "submission": [{"position": 1, "charge": 7313.49, "limit": 0.0}],
                "items": [{"position": 1, "description": "Boiler", "quantity": 1, "unit": "pcs"}],
                "priced": [
                    {
                        "position": 1,
                        "median": 6500.0,
                        "sigma": 0.5,
                        "p_covered": 0.0,
                        "kind": "goods",
                        "cap_kind": "per_item_sublimit",
                        "cap": None,
                    }
                ],
            }
        )
        + "\n"
    )
    rows = [
        row("us", "accepts", 1, 2000.0, True),
        row("us", "rejects", 1, 0.0, False),
    ]
    monkeypatch.setattr(review_mod, "runs_path", lambda: runs)
    monkeypatch.setattr(review_mod.api, "transactions", lambda game_id, team: rows)
    monkeypatch.setattr(
        review_mod.api,
        "performance",
        lambda team, game_id: {"income": 2000.0, "costs": 0.0, "net": 2000.0},
    )
    monkeypatch.setattr(
        review_mod.api,
        "standings",
        lambda game_id: [{"team_name": "us", "rank": 1, "net": 2000.0}],
    )

    result = review_mod.review(28, "us")

    assert result["items"][0]["a"] == 7313.49
    assert result["items"][0]["paid_per_acceptance"] == 2000.0
    assert result["performance"]["fraud_paid"] == 2000.0
    assert result["assessment_version"] == ASSESSMENT_VERSION
    # the policy ceiling the item was priced under is persisted for replay
    assert result["items"][0]["cap_kind"] == "per_item_sublimit"
    assert result["items"][0]["cap"] is None
