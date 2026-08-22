"""Assessment strategy variants for c2f.bench. Each maps (case, items, game_id) -> Estimates.

base      the live assessment (one Gemini 3.7 Flash call, thinking low)
ens3      three base calls in parallel, aggregated (mean p, geometric mean median, sigma
          widened by the spread between runs)
adv       base plus a second call that only hunts for reasons an item is NOT covered;
          p_covered = min(base, 1 - p_not_covered)
rules     a first call condenses the policy into a rule sheet, the assessment sees the sheet
          instead of the full policy
noimg     base without photos
imgcall   a separate vision call describes the photo per item; the assessment gets that text
          instead of the image and may only lower coverage with it
luna      base prompt on gpt-5.6-luna, reasoning high
gpro      base prompt on gemini-3.1-pro-preview, thinking high
retr      base plus verdicts of similar items from the other reviewed games as examples
det       base plus deterministic keyword checks that cap p_covered
price2    three policy voices plus a blind product-market maximum, all called in parallel
"""

import math
from concurrent.futures import ThreadPoolExecutor, TimeoutError, as_completed
from typing import Literal

from pydantic import BaseModel, Field

from c2f.assess import (
    DEADLINE,
    INSTRUCTIONS,
    LUNA_EFFORT,
    LUNA_MODEL,
    MIN_RUNS,
    SIGMA_MAX,
    ItemAssessment,
    aggregate,
    apply_caps,
    assess,
    assess_once,
    lessons_block,
    to_estimate,
)
from c2f.llm import structured
from c2f.models import Case, Estimate, LineItem


def assess_with(case: Case, items: list[LineItem], photos=None, **kw) -> list[ItemAssessment]:
    """The pre-bench single call: photos included unless given."""
    if photos is None:
        photos = [p for p in case.image_paths if "_pages" not in p]
    return assess_once(case, items, photos=photos, **kw)


def estimates(assessments: list[ItemAssessment]) -> list[Estimate]:
    return [to_estimate(a) for a in assessments]


# 1. base


def base(case, items, game_id) -> list[Estimate]:
    return estimates(assess_with(case, items))


# 2. ensemble


def ens3(case, items, game_id) -> list[Estimate]:
    with ThreadPoolExecutor(3) as ex:
        runs = list(ex.map(lambda _: assess_with(case, items), range(3)))
    return aggregate(runs)


# 3. adversarial fraud checker

ADV_INSTRUCTIONS = """You are a fraud investigator at an insurer. The claims department is
about to pay this invoice. Your only job is to find reasons why each line item should NOT
be paid under this policy for this event. Check, item by item and literally against the
policy text:
- the item is not caused by the described event, or concerns a room, object or area the
  description does not mention as affected
- an exclusion applies (wear, maintenance, preventive or precautionary work, upgrades,
  betterment, cosmetic work beyond the damaged area, consequential or liability costs)
- the policy does not name this kind of cost (vehicle, travel, shipping, installation,
  warranty, liability, administration, expert fees) and they are not a repair cost
- the same work or equipment is billed twice (a device next to a service that includes it)
- quantities or durations are implausible for the described damage
Return per item p_not_covered in [0, 1], calibrated: the probability that a strict but fair
claims expert would pay nothing for the item, and the single strongest reason."""


class FraudItem(BaseModel):
    position: int
    p_not_covered: float = Field(ge=0, le=1)
    reason: str


class FraudCheck(BaseModel):
    items: list[FraudItem]


def fraud_check(
    case: Case, items: list[LineItem], model: str | None = None
) -> dict[int, FraudItem]:
    text = (
        f"POLICY:\n{case.policy}\n\nDAMAGE DESCRIPTION:\n{case.description}\n\n"
        f"LINE ITEMS:\n{chr(10).join(i.model_dump_json() for i in items)}"
    )
    r = structured(ADV_INSTRUCTIONS, text, FraudCheck, effort="low", label="fraud", model=model)
    return {f.position: f for f in r.items}


def adv(case, items, game_id) -> list[Estimate]:
    with ThreadPoolExecutor(2) as ex:
        f_base = ex.submit(assess_with, case, items)
        f_adv = ex.submit(fraud_check, case, items)
        ests, fraud = estimates(f_base.result()), f_adv.result()
    out = []
    for e in ests:
        f = fraud.get(e.position)
        if f is None:
            out.append(e)
            continue
        p = min(e.p_covered, 1 - f.p_not_covered)
        out.append(
            e.model_copy(
                update={
                    "p_covered": p,
                    "reasoning": f"{e.reasoning} || FRAUD {f.p_not_covered:.2f}: {f.reason}",
                }
            )
        )
    return out


# 4. policy rule sheet

RULES_INSTRUCTIONS = """You condense an insurance policy wording into the rules a claims
expert needs to settle ONE specific claim. Read the whole policy. Keep only what can affect
whether the listed invoice items are paid and how much: insured perils and their
definitions, conditions of cover, every exclusion that could touch these items, what
property and costs are insured (and which ancillary costs like vehicle, travel, expert,
shipping, installation are or are not named), indemnity basis (replacement value, market
value, repair cost, ordinary prices), sums insured, per-item caps, deductibles, duties.
Quote clause numbers. Mark anything the policy leaves to a Schedule that is not provided
as 'unspecified'. Do not decide the claim."""


class RuleSheet(BaseModel):
    insured_perils: list[str]
    event_covered: str = Field(description="is the described event an insured peril, with clause")
    conditions: list[str]
    exclusions: list[str]
    insured_property_and_costs: list[str]
    ancillary_costs: list[str] = Field(
        description="vehicle, travel, expert, shipping, installation etc: named as covered, "
        "named as excluded, or not mentioned"
    )
    indemnity_basis: list[str]
    caps_and_deductibles: list[str]
    notes_for_these_items: list[str] = Field(
        description="clauses that bear on specific listed items, with item positions"
    )


def rule_sheet(case: Case, items: list[LineItem], model: str | None = None) -> str:
    text = (
        f"POLICY:\n{case.policy}\n\nDAMAGE DESCRIPTION:\n{case.description}\n\n"
        f"LINE ITEMS:\n{chr(10).join(i.model_dump_json() for i in items)}"
    )
    r = structured(RULES_INSTRUCTIONS, text, RuleSheet, effort="low", label="rules", model=model)
    return r.model_dump_json(indent=1)


def rules(case, items, game_id) -> list[Estimate]:
    sheet = rule_sheet(case, items)
    policy = f"(condensed rule sheet extracted from the full policy wording)\n{sheet}"
    return estimates(assess_with(case, items, policy=policy))


# 5. images


def noimg(case, items, game_id) -> list[Estimate]:
    return estimates(assess_with(case, items, photos=[]))


IMG_INSTRUCTIONS = """You describe claim photos for a claims expert who will not see them.
Report only what is visibly there: the scene, visible damage, objects, rooms, any text on
labels or notes. Then, for each invoice line item, say whether the photo supports it
(damage or object visible), contradicts it (object intact, room unaffected, different
object) or shows nothing relevant. Never infer damage that is not visible."""


class ImageItem(BaseModel):
    position: int
    evidence: Literal["supports", "contradicts", "none"]
    note: str


class ImageEvidence(BaseModel):
    scene: str
    items: list[ImageItem]


def image_evidence(case: Case, items: list[LineItem]) -> str:
    photos = [p for p in case.image_paths if "_pages" not in p]
    if not photos:
        return ""
    text = (
        f"DAMAGE DESCRIPTION:\n{case.description}\n\n"
        f"LINE ITEMS:\n{chr(10).join(i.model_dump_json() for i in items)}"
    )
    r = structured(IMG_INSTRUCTIONS, text, ImageEvidence, photos, effort="low", label="image")
    return r.model_dump_json(indent=1)


def imgcall(case, items, game_id) -> list[Estimate]:
    ev = image_evidence(case, items)
    extra = (
        "PHOTO EVIDENCE (written by a vision analyst; 'contradicts' lowers coverage, "
        f"'supports' or 'none' changes nothing):\n{ev}\n\n"
    )
    return estimates(assess_with(case, items, photos=[], extra=extra))


# 6. stronger models


def luna(case, items, game_id) -> list[Estimate]:
    return estimates(assess_with(case, items, model="gpt-5.6-luna", effort="high"))


def luna_low(case, items, game_id) -> list[Estimate]:
    return estimates(assess_with(case, items, model="gpt-5.6-luna", effort="low"))


def luna_med(case, items, game_id) -> list[Estimate]:
    return estimates(assess_with(case, items, model="gpt-5.6-luna", effort="medium"))


def gpro(case, items, game_id) -> list[Estimate]:
    return estimates(assess_with(case, items, model="gemini-3.1-pro-preview", effort="high"))


# 7. retrieval of verdicts from earlier games


def retr(case, items, game_id) -> list[Estimate]:
    return estimates(assess_with(case, items, extra=lessons_block(game_id)))


# 8. invoice text: trade, issuer and page grouping, which the line items alone lose


def invtext(case, items, game_id) -> list[Estimate]:
    extra = (
        "INVOICE DOCUMENTS (text layer; items may be spread over several invoices from "
        f"different trades, which matters for per-invoice rules):\n{case.invoice_text}\n\n"
    )
    return estimates(assess_with(case, items, extra=extra))


# 9. deterministic checks


def det(case, items, game_id) -> list[Estimate]:
    return apply_caps(items, estimates(assess_with(case, items)))


# 10. price by decomposition

DECOMP = (
    INSTRUCTIONS
    + """
For the price of every service item, first write in the reasoning the decomposition a German
loss adjuster would use in 2026: hours x gross hourly rate (craftsman 65 to 95 EUR/h gross,
specialist trades such as leak detection, drying technology or electrical testing 90 to
140 EUR/h, call-out minimum 1 h), plus equipment days and materials at gross retail. The
median must equal that sum. Claims experts accept customary invoice levels, not bargain
prices: do not go below the sum."""
)


def decomp(case, items, game_id) -> list[Estimate]:
    return estimates(assess_with(case, items, instructions=DECOMP))


# 11. combination: retrieval prompt, three runs aggregated, deterministic caps


def combo(case, items, game_id) -> list[Estimate]:
    """Retrieval prompt, three runs aggregated, caps, photos still in (the bench version)."""
    extra = lessons_block(game_id)
    with ThreadPoolExecutor(3) as ex:
        runs = list(ex.map(lambda _: assess_with(case, items, extra=extra), range(3)))
    return apply_caps(items, aggregate(runs))


def prod(case, items, game_id) -> list[Estimate]:
    """The live assessment, leave one game out (same as g3r_luna)."""
    return assess(case, items, exclude_game=game_id)


def g3(case, items, game_id) -> list[Estimate]:
    """Three Gemini with the full table, no Luna (the live assessment up to game 17)."""
    return assess(case, items, exclude_game=game_id, luna_runs=0, gemini_prices=True)


def g3_luna(case, items, game_id) -> list[Estimate]:
    """Three Gemini with the full table plus Luna."""
    return assess(case, items, exclude_game=game_id, gemini_prices=True)


def g3nt(case, items, game_id) -> list[Estimate]:
    """Three Gemini without the price table, no Luna."""
    return assess(case, items, exclude_game=game_id, luna_runs=0, gemini_prices=False)


def g3r(case, items, game_id) -> list[Estimate]:
    """Three Gemini with the table as low/high ranges only, no Luna."""
    return assess(case, items, exclude_game=game_id, luna_runs=0, gemini_prices="ranges")


def g3r_luna(case, items, game_id) -> list[Estimate]:
    """Three Gemini with the table as ranges plus Luna."""
    return assess(case, items, exclude_game=game_id, gemini_prices="ranges")


def g3nt_luna(case, items, game_id) -> list[Estimate]:
    """Three Gemini without the price table plus Luna."""
    return assess(case, items, exclude_game=game_id, gemini_prices=False)


# 12. independent product-market maximum

PRODUCT_INSTRUCTIONS = """You are a product and services market-pricing specialist in
Germany in 2026. Price every line item independently of insurance coverage. Do not interpret
policy clauses, exclusions, depreciation, betterment, deductibles or claim eligibility.

For each position:
1. Name the concrete make and model stated in the description. If it is not stated, name a
   specific current market equivalent at the highest quality tier that the wording can
   reasonably support. Words such as premium, expensive, designer, luxury and high-end are
   positive product-tier evidence. Do not silently replace them with an average product.
2. Give the current gross retail unit price in EUR, including VAT.
3. Give the defensible maximum gross total for the complete line item. Multiply by the stated
   quantity. For labour, rental and other services, name the concrete service or equipment and
   use the high end of a customary German 2026 invoice price. Return zero only when quantity is
   zero.

The maximum is the highest amount supported by a real current market equivalent, not a median
and not an invented unlimited price. Keep the reason to at most eight words. Return exactly one
entry for every position."""


class ProductPrice(BaseModel):
    position: int = Field(ge=1)
    concrete_object: str = Field(
        description="concrete make and model, or named specific market equivalent"
    )
    current_retail_unit_price: float = Field(ge=0)
    gross_maximum: float = Field(ge=0)
    reason: str = Field(description="at most eight words")


class ProductPrices(BaseModel):
    items: list[ProductPrice]


def product_prices(case: Case, items: list[LineItem]) -> list[ProductPrice]:
    """Blind price voice. It never receives the policy branch's prompt or numbers."""
    text = (
        f"DAMAGE DESCRIPTION:\n{case.description}\n\n"
        f"LINE ITEMS:\n{chr(10).join(i.model_dump_json() for i in items)}"
    )
    result = structured(
        PRODUCT_INSTRUCTIONS,
        text,
        ProductPrices,
        effort=LUNA_EFFORT,
        label="product_price",
        model=LUNA_MODEL,
    )
    expected = {i.position for i in items}
    returned = [p.position for p in result.items]
    if len(returned) != len(set(returned)) or set(returned) != expected:
        raise ValueError(f"product-price positions {returned}, expected {sorted(expected)}")
    by_pos = {p.position: p for p in result.items}
    return [by_pos[i.position] for i in items]


# Selected by the leave-one-game-out net-EUR sensitivity sweep documented in docs/bench.md.
PRODUCT_MERGE_FLOOR_EUR = 750.0
PRODUCT_MERGE_PIVOT_EUR = 1500.0


def merge_product_prices(
    base: list[Estimate],
    products: list[ProductPrice],
    floor_eur: float = PRODUCT_MERGE_FLOOR_EUR,
    pivot_eur: float = PRODUCT_MERGE_PIVOT_EUR,
) -> list[Estimate]:
    """Move upward toward the product maximum, with more weight on large base estimates.

    The market voice is a maximum, so a symmetric mean would misread its meaning. It can only
    raise the policy estimate. Items below the euro floor do not move. Above it, the weight
    base / (base + pivot) lets a four-figure item move materially without taking the maximum
    literally.
    """
    if floor_eur < 0 or pivot_eur <= 0:
        raise ValueError("floor_eur must be non-negative and pivot_eur must be positive")
    by_pos = {p.position: p for p in products}
    out = []
    for est in base:
        product = by_pos.get(est.position)
        if (
            product is None
            or est.stated_value
            or est.median < floor_eur
            or product.gross_maximum <= est.median
        ):
            out.append(est)
            continue
        weight = est.median / (est.median + pivot_eur)
        disagreement = math.log(product.gross_maximum / est.median)
        merged = est.median * math.exp(weight * disagreement)
        out.append(
            est.model_copy(
                update={
                    "median": round(merged, 2),
                    "sigma": min(SIGMA_MAX, math.hypot(est.sigma, weight * disagreement)),
                    "reasoning": (
                        f"{est.reasoning} || PRODUCT MAX {product.gross_maximum:.0f}: "
                        f"{product.concrete_object}"
                    ),
                }
            )
        )
    return out


def price2(case, items, game_id) -> list[Estimate]:
    """Three policy voices and one blind market-price voice, all started together."""
    extra = lessons_block(game_id)
    executor = ThreadPoolExecutor(4)
    policy_futures = [
        executor.submit(assess_once, case, items, extra=extra, prices="ranges") for _ in range(3)
    ]
    product_future = executor.submit(product_prices, case, items)
    executor.shutdown(wait=False)

    policy_runs: list[list[ItemAssessment]] = []
    product_run: list[ProductPrice] | None = None
    futures = [*policy_futures, product_future]
    try:
        for future in as_completed(futures, timeout=DEADLINE):
            try:
                result = future.result()
            except Exception as exc:
                print(f"price2 voice failed: {exc!r}")
                continue
            if future is product_future:
                product_run = result
            else:
                policy_runs.append(result)
    except TimeoutError:
        late = sum(not future.done() for future in futures)
        print(f"price2 deadline: dropped {late} voice(s) after {DEADLINE:.0f} s")

    if len(policy_runs) < MIN_RUNS:
        raise RuntimeError(f"price2 produced {len(policy_runs)}/3 valid policy runs")
    base = aggregate(policy_runs)
    merged = merge_product_prices(base, product_run) if product_run else base
    return apply_caps(items, merged)


STRATEGIES = {
    "base": base,
    "ens3": ens3,
    "adv": adv,
    "rules": rules,
    "noimg": noimg,
    "imgcall": imgcall,
    "luna": luna,
    "luna_low": luna_low,
    "luna_med": luna_med,
    "gpro": gpro,
    "retr": retr,
    "det": det,
    "invtext": invtext,
    "decomp": decomp,
    "combo": combo,
    "prod": prod,
    "g3": g3,
    "g3_luna": g3_luna,
    "g3nt": g3nt,
    "g3nt_luna": g3nt_luna,
    "g3r": g3r,
    "g3r_luna": g3r_luna,
    "price2": price2,
}
