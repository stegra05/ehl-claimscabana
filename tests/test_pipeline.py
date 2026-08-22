"""Pipeline plumbing without network: synthetic case, mocked LLM."""

import math

import pymupdf
import pytest
from pydantic import ValidationError

from c2f import assess as assess_mod
from c2f import case as case_io
from c2f import extract as extract_mod
from c2f import variants
from c2f.assess import ItemAssessment, apply_caps, to_estimate
from c2f.models import Case, Estimate, LineItem
from c2f.pricing import UNCOVERED_CHARGE, decide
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
                    trade="allg",
                    kind="service",
                    reasoning="doubt",
                ),
            ]
        )

    monkeypatch.setattr(assess_mod, "structured", fake_assess)
    ests = assess_mod.assess(case, got)
    subs = decide(ests)
    assert 0 < subs[0].charge < 800 and 0 < subs[0].limit
    assert subs[1].charge > 0 and subs[1].limit == 0


def test_sigma_from_quantiles_is_inflated_and_floored():
    wide = to_estimate(
        ItemAssessment(
            position=1,
            p_covered=1,
            price_p10=70,
            price_median=100,
            price_p90=140,
            stated_value=None,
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
            trade="",
            kind="service",
            reasoning="",
        )
    )
    assert abs(wide.sigma - math.log(2) / (2 * 1.2816) * assess_mod.SIGMA_INFLATION) < 1e-6
    assert narrow.stated_value == 100.0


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
        (11, UNCOVERED_CHARGE, 0.0),
        (13, UNCOVERED_CHARGE, 0.0),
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


def test_product_voice_is_blind_to_policy_and_other_prices(monkeypatch):
    item = LineItem(position=1, description="premium wristwatch", quantity=1, unit="pcs")
    case = Case(
        case_id="blind",
        policy="SECRET POLICY CLAUSE",
        description="Watch stolen in a robbery",
        invoice_text="",
        invoice_pdf="",
    )

    def fake_product(instructions, text, schema, **kwargs):
        assert "SECRET POLICY CLAUSE" not in text
        assert "1392" not in text
        assert "MAXIMUM" in instructions.upper()
        return variants.ProductPrices(
            items=[
                variants.ProductPrice(
                    position=1,
                    concrete_object="Omega Seamaster Diver 300M",
                    current_retail_unit_price=7200,
                    gross_maximum=7200,
                    reason="Current premium steel sports watch",
                )
            ]
        )

    monkeypatch.setattr(variants, "structured", fake_product)
    result = variants.product_prices(case, [item])
    assert result[0].concrete_object == "Omega Seamaster Diver 300M"
    assert result[0].gross_maximum == 7200


def test_product_merge_is_upward_only_and_euro_aware():
    small = Estimate(position=1, p_covered=0.9, median=50, sigma=0.2)
    large = Estimate(position=2, p_covered=0.9, median=2000, sigma=0.2)
    stated = Estimate(position=3, p_covered=1, median=400, sigma=0.2, stated_value=400)
    products = [
        variants.ProductPrice(
            position=1,
            concrete_object="small item",
            current_retail_unit_price=100,
            gross_maximum=100,
            reason="high retail",
        ),
        variants.ProductPrice(
            position=2,
            concrete_object="premium item",
            current_retail_unit_price=8000,
            gross_maximum=8000,
            reason="high retail",
        ),
        variants.ProductPrice(
            position=3,
            concrete_object="stated item",
            current_retail_unit_price=900,
            gross_maximum=900,
            reason="high retail",
        ),
    ]
    merged = variants.merge_product_prices([small, large, stated], products)
    assert merged[0] == small
    assert merged[1].median > 4000
    assert merged[1].p_covered == large.p_covered
    assert merged[2] == stated

    lower_max = products[0].model_copy(update={"gross_maximum": 30})
    assert variants.merge_product_prices([small], [lower_max])[0] == small
