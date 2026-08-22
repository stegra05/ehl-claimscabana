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
        row("us", "sloppy", 2, 80.0, True),
        row("us", "zero", 3, 0.0, False),  # fraud nobody paid: charge unknown
        row("us", "sloppy", 3, 0.0, False),
        row("us", "zero", 4, 0.0, True),  # charged 0
        row("us", "sloppy", 4, 0.0, True),
        row("them", "us", 1, 70.0, False),
    ]
    out = charges(rows, "us")
    assert out[1] == {"a": 50.0, "verdict": "fair", "accepted_by": ["sloppy"]}
    assert out[2] == {"a": 80.0, "verdict": "fraud", "accepted_by": ["sloppy"]}
    assert out[3] == {"a": None, "verdict": "fraud", "accepted_by": []}
    assert out[4]["verdict"] == "zero"
    assert "them" not in {r for r in out}
