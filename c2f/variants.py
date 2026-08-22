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
"""

import json
import math
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from c2f.assess import (
    INSTRUCTIONS,
    SIGMA_MAX,
    Assessment,
    ItemAssessment,
    price_table,
    to_estimate,
)
from c2f.llm import structured
from c2f.models import Case, Estimate, LineItem

GAMES = Path("out/games.jsonl")


def assess_with(
    case: Case,
    items: list[LineItem],
    policy: str | None = None,
    photos: list[str] | None = None,
    extra: str = "",
    instructions: str = INSTRUCTIONS,
    model: str | None = None,
    effort: str = "low",
) -> list[ItemAssessment]:
    if photos is None:
        photos = [p for p in case.image_paths if "_pages" not in p]
    text = (
        f"POLICY:\n{policy if policy is not None else case.policy}\n\n"
        f"DAMAGE DESCRIPTION:\n{case.description}\n\n"
        f"LINE ITEMS:\n{chr(10).join(i.model_dump_json() for i in items)}\n\n"
        f"{extra}"
        f"MARKET PRICES (gross EUR, trade,item,unit,low,median,high):\n{price_table()}"
    )
    result = structured(
        instructions, text, Assessment, photos, effort=effort, label="assess", model=model
    )
    by_pos = {a.position: a for a in result.items}
    return [by_pos[i.position] for i in items]


def estimates(assessments: list[ItemAssessment]) -> list[Estimate]:
    return [to_estimate(a) for a in assessments]


# 1. base


def base(case, items, game_id) -> list[Estimate]:
    return estimates(assess_with(case, items))


# 2. ensemble


def aggregate(runs: list[list[ItemAssessment]]) -> list[Estimate]:
    out = []
    for per_item in zip(*runs, strict=True):
        ests = [to_estimate(a) for a in per_item]
        logs = [math.log(e.median) for e in ests if e.median > 0]
        if logs:
            mu = sum(logs) / len(logs)
            between = sum((x - mu) ** 2 for x in logs) / len(logs)
            within = sum(e.sigma**2 for e in ests) / len(ests)
            sigma = min(math.sqrt(within + between), SIGMA_MAX)
            median = math.exp(mu)
        else:
            median, sigma = 0.0, SIGMA_MAX
        stated = [e.stated_value for e in ests if e.stated_value]
        kinds = [e.kind for e in ests]
        out.append(
            Estimate(
                position=ests[0].position,
                p_covered=sum(e.p_covered for e in ests) / len(ests),
                median=round(median, 2),
                sigma=sigma,
                stated_value=stated[0] if len(stated) * 2 >= len(ests) else None,
                kind=max(set(kinds), key=kinds.count),
                reasoning=" | ".join(f"p={e.p_covered:.2f} m={e.median:.0f}" for e in ests),
            )
        )
    return out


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


def lessons(exclude_game: int) -> str:
    lines = []
    for line in GAMES.read_text().splitlines():
        g = json.loads(line)
        if g["game_id"] == exclude_game:
            continue
        for it in g["items"]:
            verdicts = [it["verdict"]] + [x["verdict"] for x in it["incoming"]]
            if it["t_lo"] > 0:
                lines.append(
                    f"- '{it['description']}': covered, expert value at least {it['t_lo']:.0f} EUR"
                )
            elif "fraud" in verdicts:
                hi = (
                    f" (a charge of {it['t_hi']:.0f} EUR was already rejected as excessive)"
                    if it["t_hi"]
                    else ""
                )
                lines.append(f"- '{it['description']}': not paid{hi}")
    return "\n".join(lines)


def retr(case, items, game_id) -> list[Estimate]:
    ex = lessons(game_id)
    extra = (
        "VERDICTS OF THE SAME CLAIMS EXPERT ON EARLIER, UNRELATED CLAIMS (same policy style; "
        f"use them to calibrate coverage and price levels):\n{ex}\n\n"
    )
    return estimates(assess_with(case, items, extra=extra))


# 8. invoice text: trade, issuer and page grouping, which the line items alone lose


def invtext(case, items, game_id) -> list[Estimate]:
    extra = (
        "INVOICE DOCUMENTS (text layer; items may be spread over several invoices from "
        f"different trades, which matters for per-invoice rules):\n{case.invoice_text}\n\n"
    )
    return estimates(assess_with(case, items, extra=extra))


# 9. deterministic checks

ANCILLARY = re.compile(
    r"\b(vehicle|travel|fahrt|anfahrt|shipping|versand|warranty|garantie|liability|haftung|"
    r"administration|bearbeitung|handling)\b",
    re.I,
)
BETTERMENT = re.compile(r"\b(premium|upgrade|high[- ]quality|hochwertig|luxus|luxury)\b", re.I)
EQUIPMENT = re.compile(r"\b(dryer|fan|trockner|ventilator|lüfter|dehumidifier|entfeuchter)\b", re.I)
DRYING_SERVICE = re.compile(r"\b(room drying|raumtrocknung|trocknung|drying)\b", re.I)
PREVENTIVE = re.compile(r"\b(preventive|precautionary|vorsorglich|vorbeugend)\b", re.I)


def det_flags(items: list[LineItem]) -> dict[int, list[str]]:
    flags: dict[int, list[str]] = {i.position: [] for i in items}
    has_drying = any(
        DRYING_SERVICE.search(i.description) and not EQUIPMENT.search(i.description) for i in items
    )
    for i in items:
        d = i.description
        if ANCILLARY.search(d):
            flags[i.position].append("ancillary")
        # betterment is not a cap: game 1 paid the premium skirting at the standard grade
        if has_drying and EQUIPMENT.search(d):
            flags[i.position].append("duplicate")
        if PREVENTIVE.search(d):
            flags[i.position].append("preventive")
    return flags


DET_CAP = 0.3


def apply_det(items: list[LineItem], ests: list[Estimate]) -> list[Estimate]:
    flags = det_flags(items)
    out = []
    for e in ests:
        f = flags.get(e.position, [])
        if f:
            e = e.model_copy(
                update={
                    "p_covered": min(e.p_covered, DET_CAP),
                    "reasoning": f"{e.reasoning} || DET {f}",
                }
            )
        out.append(e)
    return out


def det(case, items, game_id) -> list[Estimate]:
    return apply_det(items, estimates(assess_with(case, items)))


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
    extra = (
        "VERDICTS OF THE SAME CLAIMS EXPERT ON EARLIER, UNRELATED CLAIMS (same policy style; "
        f"use them to calibrate coverage and price levels):\n{lessons(game_id)}\n\n"
    )
    with ThreadPoolExecutor(3) as ex:
        runs = list(ex.map(lambda _: assess_with(case, items, extra=extra), range(3)))
    return apply_det(items, aggregate(runs))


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
}
