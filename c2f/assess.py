"""LLM call 2: coverage and fair gross price per line item, combined into Estimates."""

import csv
import math
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from c2f.llm import structured
from c2f.models import Case, Estimate, LineItem

PRICES = Path(__file__).resolve().parent.parent / "data" / "prices.csv"

# LLM intervals are overconfident (docs/research.md); widen them and never go below a floor.
SIGMA_INFLATION = 1.0
SIGMA_MIN = 0.2
SIGMA_MAX = 0.5
Z90 = 1.2816  # 10% / 90% quantiles of a normal
COVERAGE_AUDIT_BELOW = 0.5
COVERAGE_AUDIT_UPGRADE = 0.7

INSTRUCTIONS = """You are a senior insurance claims expert (property, motor, theft, liability)
reviewing an invoice against a policy and a damage description. Documents may be English or
German. For each line item decide:
1. p_covered in [0, 1]: is the item covered by the policy text AND caused by the described
   event? Check the insured event, conditions of cover, exclusions and duties literally.
   Use exact 0 or 1 only when the policy wording makes the answer certain; otherwise express
   uncertainty with an intermediate probability.
   Items unrelated to the event, excluded, wear, pre-existing damage, cosmetic work beyond
   the damaged area, upgrades or betterment ("premium", "high-quality", "upgrade to"), or
   quantities implausible for the event are not covered. Equipment or labour already
   included in another line item (e.g. drying devices next to a room drying item) is billed
   twice: the duplicate is not covered. Vehicle, travel or small ancillary fees are doubtful
   unless the policy names them.
2. the fair gross total price in EUR (incl. VAT) for the whole line item (quantity times
   unit price) that a claims expert would accept as the MAXIMUM reasonable amount: median,
   10% and 90% quantile. Apply the policy's indemnity rules (market value, replacement
   value, sum insured, caps, deductible) and any value stated in the description (if the
   description says the item was worth 420 EUR, the expert accepts exactly 420: return it
   as stated_value). Otherwise stated_value is null and
   use customary German market prices 2026; treat the price table as raw market data.
Be calibrated: the 10-90 interval should contain the true expert value 80% of the time.
Return one entry per item with the same position numbers."""

COVERAGE_AUDIT_INSTRUCTIONS = """You are the second, independent insurance coverage
reviewer. The first reviewer classified the supplied line items below the charging threshold.
Audit only those items to catch false exclusions. Read the policy and damage description
literally. An invoice line is covered only when the policy affirmatively covers it and it has a
direct causal link to the described event. Do not treat the invoice itself as evidence of cover.
Keep explicit exclusions, betterment, duplicates and unrelated work excluded. Set
coverage_supported=true only when both policy support and causation are clear, and cite the
relevant facts in reasoning. Return a complete revised assessment, including conditional market
price quantiles, for every supplied candidate. Avoid probabilities exactly 0 or 1 unless the
policy wording makes the answer certain."""


class ItemAssessment(BaseModel):
    position: int
    p_covered: float = Field(ge=0, le=1)
    price_p10: float
    price_median: float
    price_p90: float
    stated_value: float | None = Field(
        description="the item's fair gross total if the policy or description states it "
        "outright (e.g. 'worth 420 Euros', a sum insured cap that binds), else null"
    )
    trade: str
    kind: Literal["service", "goods"] = Field(
        description="service: labour, craftsman work, rental, fees; goods: a replacement "
        "product or part with a retail price"
    )
    reasoning: str


class Assessment(BaseModel):
    items: list[ItemAssessment]


class CoverageAuditItem(ItemAssessment):
    coverage_supported: bool


class CoverageAudit(BaseModel):
    items: list[CoverageAuditItem]


def price_table() -> str:
    with PRICES.open() as f:
        return "\n".join(",".join(row) for row in csv.reader(f))


def assess(case: Case, items: list[LineItem]) -> list[Estimate]:
    photos = [p for p in case.image_paths if "_pages" not in p]
    text = (
        f"POLICY:\n{case.policy}\n\nDAMAGE DESCRIPTION:\n{case.description}\n\n"
        f"LINE ITEMS:\n{chr(10).join(i.model_dump_json() for i in items)}\n\n"
        f"MARKET PRICES (gross EUR, trade,item,unit,low,median,high):\n{price_table()}"
    )
    result = structured(INSTRUCTIONS, text, Assessment, photos, effort="low", label="assess")
    by_pos = {a.position: a for a in result.items}
    by_pos = audit_low_coverage(case, items, by_pos, photos)
    return [to_estimate(by_pos[i.position]) for i in items]


def audit_low_coverage(
    case: Case,
    items: list[LineItem],
    assessments: dict[int, ItemAssessment],
    photos: list[str],
) -> dict[int, ItemAssessment]:
    """Second-pass review of items that the primary assessment would charge at zero."""
    candidates = [i for i in items if assessments[i.position].p_covered < COVERAGE_AUDIT_BELOW]
    if not candidates:
        return assessments
    first = [assessments[i.position].model_dump() for i in candidates]
    text = (
        f"POLICY:\n{case.policy}\n\nDAMAGE DESCRIPTION:\n{case.description}\n\n"
        f"CANDIDATE LINE ITEMS:\n{chr(10).join(i.model_dump_json() for i in candidates)}\n\n"
        f"FIRST REVIEW:\n{chr(10).join(str(a) for a in first)}\n\n"
        f"MARKET PRICES (gross EUR, trade,item,unit,low,median,high):\n{price_table()}"
    )
    try:
        result = structured(
            COVERAGE_AUDIT_INSTRUCTIONS,
            text,
            CoverageAudit,
            photos,
            effort="low",
            label="coverage_audit",
        )
    except Exception as exc:
        print(f"coverage audit failed, keeping first assessment ({str(exc)[:100]})")
        return assessments
    revised = dict(assessments)
    candidates_by_pos = {i.position for i in candidates}
    for audited in result.items:
        if (
            audited.position in candidates_by_pos
            and audited.coverage_supported
            and audited.p_covered >= COVERAGE_AUDIT_UPGRADE
        ):
            original = assessments[audited.position]
            update = audited.model_dump(exclude={"coverage_supported"})
            update["reasoning"] = (
                f"{audited.reasoning} [coverage audit upgraded p_covered "
                f"from {original.p_covered:.2f}]"
            )
            revised[audited.position] = ItemAssessment(**update)
    return revised


def to_estimate(a: ItemAssessment) -> Estimate:
    median = max(a.price_median, 0.0)
    if median <= 0 or a.price_p90 <= 0 or a.price_p10 <= 0:
        sigma = SIGMA_MAX
    else:
        sigma = (math.log(a.price_p90) - math.log(a.price_p10)) / (2 * Z90) * SIGMA_INFLATION
    sigma = min(max(sigma, SIGMA_MIN), SIGMA_MAX)
    return Estimate(
        position=a.position,
        p_covered=a.p_covered,
        median=median,
        sigma=sigma,
        stated_value=a.stated_value if a.stated_value and a.stated_value > 0 else None,
        kind=a.kind,
        trade=a.trade.strip().lower() or "unknown",
        reasoning=f"[{a.trade}] {a.reasoning}",
    )
