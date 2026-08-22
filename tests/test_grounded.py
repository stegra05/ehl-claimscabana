import json
import math

from c2f.grounded import CatalogComponent, evaluate_history, quote_voice, support_price


def component(
    item: str,
    quantity: float = 1,
    confidence: float = 1,
    trade: str = "sanitaer",
    unit: str = "Stk",
) -> CatalogComponent:
    return CatalogComponent(
        trade=trade,
        item=item,
        unit=unit,
        quantity=quantity,
        confidence=confidence,
    )


def test_exact_catalogue_rows_are_calculated_in_code():
    quote = quote_voice(
        [
            component("Wasserhahn tauschen (Arbeit)"),
            component("Armatur Standard Material"),
        ]
    )
    assert quote is not None
    assert quote.low == 180
    assert quote.median == 300
    assert quote.high == 520
    assert quote.sources == (
        "sanitaer/Armatur Standard Material 1 Stk",
        "sanitaer/Wasserhahn tauschen (Arbeit) 1 Stk",
    )


def test_unknown_or_renamed_row_rejects_the_whole_voice():
    assert quote_voice([component("Approximately a water tap")]) is None


def test_one_voice_is_logged_but_never_used():
    result = support_price(
        100,
        0.2,
        [[component("Wasserhahn tauschen (Arbeit)")], []],
    )
    assert result.candidate_median == 150
    assert result.supported_median is None
    assert not result.used
    assert result.reason == "fewer than two voices"


def test_two_agreeing_voices_apply_a_capped_log_space_correction():
    evidence = [component("Klimageraet Split-Geraet Ersatz Standard", trade="elektronik")]
    result = support_price(200, 0.2, [evidence, evidence, []])
    assert result.used
    # Candidate is 7x the base, but the correction is capped at 2x before its 25% weight.
    assert result.candidate_median == 1400
    assert result.supported_median == round(200 * math.pow(2, 0.25), 2)
    assert result.confidence == 1


def test_disagreeing_voices_leave_the_base_unchanged():
    low = [component("Wasserhahn tauschen (Arbeit)")]
    high = [component("Waschbecken tauschen inkl. Material")]
    result = support_price(200, 0.2, [low, high])
    assert not result.used
    assert result.reason == "catalogue components disagree"


def test_similarly_priced_but_different_components_do_not_form_consensus():
    labour = [component("Wasserhahn tauschen (Arbeit)")]
    material = [component("Armatur Standard Material")]
    result = support_price(150, 0.2, [labour, material])
    assert result.candidate_median == 150
    assert not result.used
    assert result.reason == "catalogue components disagree"


def test_component_order_does_not_break_exact_consensus():
    labour = component("Wasserhahn tauschen (Arbeit)")
    material = component("Armatur Standard Material")
    result = support_price(250, 0.2, [[labour, material], [material, labour]])
    assert result.used
    assert result.candidate_median == 300


def test_low_confidence_evidence_is_not_used():
    evidence = [component("Wasserhahn tauschen (Arbeit)", confidence=0.6)]
    result = support_price(140, 0.2, [evidence, evidence])
    assert not result.used
    assert result.reason == "catalogue confidence too low"


def test_catalogue_never_makes_uncertainty_narrower():
    evidence = [component("Wasserhahn tauschen (Arbeit)")]
    result = support_price(140, 0.5, [evidence, evidence])
    assert result.used
    assert result.sigma == 0.5


def test_history_evaluation_compares_logged_candidates(tmp_path):
    path = tmp_path / "games.jsonl"
    path.write_text(
        json.dumps(
            {
                "items": [
                    {
                        "t_lo": 90,
                        "t_hi": 110,
                        "llm_median": 60,
                        "grounded_median": 100,
                        "grounded_supported_median": 90,
                        "median": 90,
                        "grounded_eligible": True,
                    },
                    {
                        "t_lo": 180,
                        "t_hi": 220,
                        "llm_median": 200,
                        "grounded_median": 300,
                        "grounded_supported_median": 220,
                        "median": 220,
                        "grounded_eligible": False,
                    },
                ]
            }
        )
    )
    result = evaluate_history(path)
    assert result["items"] == 1
    assert result["eligible"] == 1
    assert result["grounded_wins"] == 1
    assert result["llm_wins"] == 0
