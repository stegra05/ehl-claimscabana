"""Pipeline plumbing without network: synthetic case, mocked LLM."""

import csv
import math

import pymupdf
import pytest
from pydantic import ValidationError

from c2f import assess as assess_mod
from c2f import case as case_io
from c2f import extract as extract_mod
from c2f.assess import ItemAssessment, apply_caps, to_estimate
from c2f.models import Estimate, LineItem
from c2f.pricing import FLOOR_CHARGE, decide
from c2f.run import provisional_submission


def make_case(tmp_path):
    (tmp_path / "policy.txt").write_text("Hausratversicherung. Leitungswasser gedeckt.")
    (tmp_path / "description.txt").write_text("Rohrbruch in der Küche, Laminat aufgequollen.")
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((50, 80), "Pos 1  Laminat verlegen  25 m2\nPos 2  Anfahrt  1 psch")
    doc.save(tmp_path / "invoices.pdf")
    return tmp_path


def test_load_renders_pages_and_reads_text(tmp_path):
    case = case_io.load(make_case(tmp_path), "case_x")
    assert "Laminat" in case.invoice_text and case.policy.startswith("Hausrat")
    assert len(case.image_paths) == 1 and case.image_paths[0].endswith("page1.png")


def test_extract_and_assess_with_mocked_llm(tmp_path, monkeypatch):
    case = case_io.load(make_case(tmp_path))
    items = [
        LineItem(position=2, description="Anfahrt", quantity=1, unit="psch"),
        LineItem(position=1, description="Laminat verlegen", quantity=25, unit="m2"),
    ]
    monkeypatch.setattr(
        extract_mod, "structured", lambda *a, **k: extract_mod.Extraction(items=items)
    )
    got = extract_mod.extract(case)
    assert [i.position for i in got] == [1, 2]

    def fake_assess(instructions, text, schema, photos, **kw):
        assert "POLICY" in text and "Laminat" in text and "kfz," in text
        return assess_mod.Assessment(
            items=[
                ItemAssessment(
                    position=1,
                    p_covered=0.95,
                    price_p10=600,
                    price_median=800,
                    price_p90=1000,
                    stated_value=None,
                    cap_kind="none",
                    cap_amount=None,
                    trade="boden",
                    kind="service",
                    reasoning="ok",
                ),
                ItemAssessment(
                    position=2,
                    p_covered=0.3,
                    price_p10=30,
                    price_median=40,
                    price_p90=60,
                    stated_value=None,
                    cap_kind="none",
                    cap_amount=None,
                    trade="allg",
                    kind="service",
                    reasoning="doubt",
                ),
            ]
        )

    monkeypatch.setattr(assess_mod, "structured", fake_assess)
    ests = assess_mod.assess(case, got)
    subs = decide(ests)
    # covered: charged at the median we believe, and accepted at least that far
    assert subs[0].charge == 800.0 and subs[0].limit >= subs[0].charge
    # doubted: still charged, as a free bet, but never accepted
    assert 0 < subs[1].charge < 40.0 and subs[1].limit == 0


def test_sigma_from_quantiles_is_inflated_and_floored():
    wide = to_estimate(
        ItemAssessment(
            position=1,
            p_covered=1,
            price_p10=70,
            price_median=100,
            price_p90=140,
            stated_value=None,
            cap_kind="none",
            cap_amount=None,
            trade="",
            kind="service",
            reasoning="",
        )
    )
    narrow = to_estimate(
        ItemAssessment(
            position=1,
            p_covered=1,
            price_p10=98,
            price_median=100,
            price_p90=102,
            stated_value=100.0,
            cap_kind="none",
            cap_amount=None,
            trade="",
            kind="service",
            reasoning="",
        )
    )
    assert abs(wide.sigma - math.log(2) / (2 * 1.2816) * assess_mod.SIGMA_INFLATION) < 1e-6
    assert narrow.stated_value == 100.0


def test_aggregate_votes_on_the_policy_cap():
    """The kind needs a majority of the voices, the amount half of them, like a stated value."""

    def voice(cap_kind, cap_amount):
        return [
            ItemAssessment(
                position=1,
                p_covered=1,
                price_p10=6000,
                price_median=7500,
                price_p90=9000,
                stated_value=None,
                cap_kind=cap_kind,
                cap_amount=cap_amount,
                trade="",
                kind="goods",
                reasoning="",
            )
        ]

    [agreed] = assess_mod.aggregate(
        [
            voice("per_item_sublimit", 3000),
            voice("per_item_sublimit", None),
            voice("per_item_sublimit", 3200),
            voice("none", None),
        ]
    )
    assert agreed.cap_kind == "per_item_sublimit" and agreed.cap == 3100.0
    [split] = assess_mod.aggregate([voice("per_item_sublimit", None), voice("agreed_value", None)])
    assert split.cap_kind == "none" and split.cap is None


def test_line_item_rejects_non_positive_position():
    with pytest.raises(ValidationError):
        LineItem(position=0, description="invalid", quantity=1, unit="pcs")


def test_provisional_submission_preserves_gapped_positions():
    items = [
        LineItem(position=11, description="before gap", quantity=1, unit="pcs"),
        LineItem(position=13, description="after gap", quantity=1, unit="pcs"),
    ]
    subs = provisional_submission(items)
    assert [(s.position, s.charge, s.limit) for s in subs] == [
        (11, FLOOR_CHARGE, 0.0),
        (13, FLOOR_CHARGE, 0.0),
    ]


def test_assessment_survives_one_failed_run(monkeypatch, tmp_path):
    item = LineItem(position=1, description="floor cleaning", quantity=1, unit="pcs")
    result = ItemAssessment(
        position=1,
        p_covered=0.9,
        price_p10=80,
        price_median=100,
        price_p90=120,
        stated_value=None,
        cap_kind="none",
        cap_amount=None,
        trade="cleaning",
        kind="service",
        reasoning="covered",
    )
    calls = 0

    def sometimes_fails(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise TimeoutError("model timeout")
        return [result]

    monkeypatch.setattr(assess_mod, "assess_once", sometimes_fails)
    case = case_io.load(make_case(tmp_path))
    estimates = assess_mod.assess(case, [item])
    assert len(estimates) == 1
    assert estimates[0].position == 1
    assert estimates[0].median == 100


def test_assessment_voice_contracts(monkeypatch, tmp_path):
    case = case_io.load(make_case(tmp_path))
    items = [LineItem(position=2, description="TV", quantity=1, unit="pcs")]
    calls = []

    def fake_structured(instructions, text, schema, photos, **kwargs):
        calls.append((text, schema, kwargs))
        common = {
            "position": 2,
            "p_covered": 0.9,
            "price_p10": 500,
            "price_median": 700,
            "price_p90": 900,
            "stated_value": None,
            "cap_kind": "none",
            "cap_amount": None,
            "kind": "goods",
        }
        if schema is assess_mod.LeanAssessment:
            return schema(items=[assess_mod.LeanItemAssessment(**common, reason="covered TV")])
        return schema(items=[ItemAssessment(**common, trade="electronics", reasoning="covered TV")])

    monkeypatch.setattr(assess_mod, "structured", fake_structured)
    assess_mod.assess_once(case, items)
    assess_mod.assess_once(
        case,
        items,
        model=assess_mod.LUNA_MODEL,
        effort=assess_mod.LUNA_EFFORT,
        prices=False,
        lean=True,
    )

    gemini_text, gemini_schema, _ = calls[0]
    luna_text, luna_schema, luna_kwargs = calls[1]
    price_block = gemini_text.split("MARKET PRICE RANGES", 1)[1]
    header, first_row = price_block.splitlines()[1:3]
    with assess_mod.PRICES.open() as source:
        expected = next(csv.DictReader(source))
    assert assess_mod.GEMINI_RUNS == 2
    assert assess_mod.GEMINI_EFFORT == "medium"
    assert assess_mod.DEADLINE == 35.0
    assert gemini_schema is assess_mod.Assessment
    assert header == "trade,item,unit,low,high"
    assert first_row == ",".join(
        expected[column] for column in ("trade", "item", "unit", "low", "high")
    )
    assert luna_schema is assess_mod.LeanAssessment
    assert "MARKET PRICE RANGES" not in luna_text
    assert luna_kwargs["model"] == assess_mod.LUNA_MODEL
    assert luna_kwargs["effort"] == assess_mod.LUNA_EFFORT


@pytest.mark.parametrize("positions", [[2, 2], [2]])
def test_assessment_rejects_duplicate_or_missing_positions(positions, monkeypatch, tmp_path):
    case = case_io.load(make_case(tmp_path))
    items = [
        LineItem(position=2, description="TV", quantity=1, unit="pcs"),
        LineItem(position=7, description="Speaker", quantity=1, unit="pcs"),
    ]

    def malformed(*args, **kwargs):
        return assess_mod.Assessment(
            items=[
                ItemAssessment(
                    position=position,
                    p_covered=0.9,
                    price_p10=100,
                    price_median=150,
                    price_p90=200,
                    stated_value=None,
                    cap_kind="none",
                    cap_amount=None,
                    trade="electronics",
                    kind="goods",
                    reasoning="covered",
                )
                for position in positions
            ]
        )

    monkeypatch.setattr(assess_mod, "structured", malformed)
    with pytest.raises(ValueError, match="assessment positions"):
        assess_mod.assess_once(case, items)


def test_semantic_keywords_do_not_override_policy_assessment():
    items = [
        LineItem(position=1, description="Drying of floor area", quantity=1, unit="pcs"),
        LineItem(position=2, description="Drying unit rental", quantity=1, unit="pcs"),
        LineItem(position=3, description="Travel and transport", quantity=1, unit="pcs"),
        LineItem(position=4, description="Unclaimed work", quantity=0, unit="pcs"),
    ]
    estimates = [Estimate(position=i.position, p_covered=0.9, median=100, sigma=0.2) for i in items]
    capped = apply_caps(items, estimates)
    assert [e.p_covered for e in capped] == [0.9, 0.9, 0.9, assess_mod.CAP]
