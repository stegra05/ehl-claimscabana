"""Pipeline plumbing without network: synthetic case, mocked LLM."""

import math

import pymupdf

from c2f import assess as assess_mod
from c2f import case as case_io
from c2f import extract as extract_mod
from c2f.assess import ItemAssessment, to_estimate
from c2f.models import LineItem
from c2f.pricing import decide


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
        if schema is assess_mod.CoverageAudit:
            return assess_mod.CoverageAudit(
                items=[
                    assess_mod.CoverageAuditItem(
                        position=2,
                        p_covered=0.3,
                        price_p10=30,
                        price_median=40,
                        price_p90=60,
                        stated_value=None,
                        trade="allg",
                        kind="service",
                        reasoning="still doubtful",
                        coverage_supported=False,
                    )
                ]
            )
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
    assert subs[1].charge == 0 and subs[1].limit == 0
    assert ests[0].trade == "boden"


def test_coverage_audit_upgrades_only_supported_candidate(tmp_path, monkeypatch):
    case = case_io.load(make_case(tmp_path))
    items = [LineItem(position=1, description="Laminat verlegen", quantity=25, unit="m2")]
    first = ItemAssessment(
        position=1,
        p_covered=0.1,
        price_p10=500,
        price_median=700,
        price_p90=900,
        stated_value=None,
        trade="boden",
        kind="service",
        reasoning="first review excluded it",
    )

    def fake_audit(*args, **kwargs):
        return assess_mod.CoverageAudit(
            items=[
                assess_mod.CoverageAuditItem(
                    **(
                        first.model_dump()
                        | {
                            "p_covered": 0.85,
                            "reasoning": "direct water damage is covered",
                            "coverage_supported": True,
                        }
                    )
                )
            ]
        )

    monkeypatch.setattr(assess_mod, "structured", fake_audit)
    revised = assess_mod.audit_low_coverage(case, items, {1: first}, [])
    assert revised[1].p_covered == 0.85
    assert "upgraded" in revised[1].reasoning


def test_coverage_audit_failure_keeps_first_assessment(tmp_path, monkeypatch):
    case = case_io.load(make_case(tmp_path))
    items = [LineItem(position=1, description="Laminat verlegen", quantity=25, unit="m2")]
    first = ItemAssessment(
        position=1,
        p_covered=0.1,
        price_p10=500,
        price_median=700,
        price_p90=900,
        stated_value=None,
        trade="boden",
        kind="service",
        reasoning="first review",
    )

    def fail(*args, **kwargs):
        raise TimeoutError("audit unavailable")

    monkeypatch.setattr(assess_mod, "structured", fail)
    revised = assess_mod.audit_low_coverage(case, items, {1: first}, [])
    assert revised[1] == first


def test_coverage_audit_skips_call_when_no_item_would_be_zero(tmp_path, monkeypatch):
    case = case_io.load(make_case(tmp_path))
    items = [LineItem(position=1, description="Laminat verlegen", quantity=25, unit="m2")]
    first = ItemAssessment(
        position=1,
        p_covered=0.8,
        price_p10=500,
        price_median=700,
        price_p90=900,
        stated_value=None,
        trade="boden",
        kind="service",
        reasoning="covered",
    )

    def unexpected_call(*args, **kwargs):
        raise AssertionError("audit should not run")

    monkeypatch.setattr(assess_mod, "structured", unexpected_call)
    revised = assess_mod.audit_low_coverage(case, items, {1: first}, [])
    assert revised[1] == first


def test_sigma_from_quantiles_is_inflated_and_floored():
    wide = to_estimate(
        ItemAssessment(
            position=0,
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
            position=0,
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
