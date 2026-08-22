"""Assessment: coverage and fair gross price per line item, combined into Estimates.

Three parallel Gemini calls on the same prompt, aggregated in log space (docs/bench.md: the
ensemble halves the run-to-run spread). The prompt carries the verdicts of earlier reviewed
games (retrieval, +25% net) and no photo (the photos carry no item evidence and lower the
prices). Keyword caps catch ancillary fees and duplicate equipment the expert never pays.
"""

import csv
import json
import math
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from c2f.llm import structured
from c2f.models import Case, Estimate, LineItem

DATA = Path(__file__).resolve().parent.parent / "data"
PRICES = DATA / "prices.csv"
GAMES = Path("out/games.jsonl") if Path("out/games.jsonl").exists() else DATA / "games.jsonl"
RUNS = 3
MIN_RUNS = 2
MAX_LESSONS = 40

# LLM intervals are overconfident (docs/research.md); widen them and never go below a floor.
SIGMA_INFLATION = 1.0
SIGMA_MIN = 0.2
SIGMA_MAX = 0.5
Z90 = 1.2816  # 10% / 90% quantiles of a normal

last_raw: list[dict] = []  # the LLM's own numbers (p10, p90, trade, reasoning) of the last call

INSTRUCTIONS = """You are a senior insurance claims expert (property, motor, theft, liability)
reviewing an invoice against a policy and a damage description. Documents may be English or
German. For each line item decide:
1. p_covered in [0, 1]: is the item covered by the policy text AND caused by the described
   event? Check the insured event, conditions of cover, exclusions and duties literally.
   Items unrelated to the event, excluded, wear, pre-existing damage, cosmetic work beyond
   the damaged area, preventive or precautionary work on undamaged parts, or quantities
   implausible for the event are not covered. Equipment rental, labour and a named service
   may be separate covered costs; call an item a duplicate only when the invoice descriptions
   clearly bill the same scope twice. Vehicle, travel, shipping, installation, warranty,
   liability and administration costs depend on the policy and the event; never exclude them
   from a keyword alone. An item listed without a quantity is not claimed.
   Upgrades and betterment ("premium", "high-quality", "upgrade to") of a damaged building
   part ARE covered, but only at the price of the cheapest standard-grade equivalent of
   what was there before (e.g. basic ceramic tiles, softwood skirting); price them
   accordingly.
2. the fair gross total price in EUR (incl. VAT) for the whole line item (quantity times
   unit price) that a claims expert would accept as the MAXIMUM reasonable amount: median,
   10% and 90% quantile. Apply the policy's indemnity rules (market value, replacement
   value, sum insured, caps, deductible) and any value stated in the description (if the
   description says the item was worth 420 EUR, the expert accepts exactly 420: return it
   as stated_value). Otherwise stated_value is null and
   use customary German market prices 2026; treat the price table as raw market data.
   Stolen or destroyed personal valuables (watches, jewellery, phones, bikes, bags) are paid
   at the replacement value of the item that was actually lost. When no brand, model or
   price is given, the wording of the description is the only price signal: "expensive",
   "luxury", "designer", "premium", "high-end" mean the luxury tier of the price table,
   not an average item (an "expensive watch" taken in an armed robbery is a 5000 to 10000
   EUR watch; when in doubt between tiers take the lower one). Do not discount a guessed
   value for betterment, depreciation or a policy sub-limit whose amount is not stated; the
   expert pays the full replacement value.
Be calibrated: the 10-90 interval should contain the true expert value 80% of the time.
Return one entry per item with the same position numbers."""


class ItemAssessment(BaseModel):
    position: int = Field(ge=1)
    p_covered: float = Field(ge=0, le=1)
    price_p10: float = Field(ge=0)
    price_median: float = Field(ge=0)
    price_p90: float = Field(ge=0)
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

    @model_validator(mode="after")
    def ordered_prices(self) -> "ItemAssessment":
        if not self.price_p10 <= self.price_median <= self.price_p90:
            raise ValueError("expected price_p10 <= price_median <= price_p90")
        return self


class Assessment(BaseModel):
    items: list[ItemAssessment]


def price_table() -> str:
    with PRICES.open() as f:
        return "\n".join(",".join(row) for row in csv.reader(f))


def lessons(exclude_game: int | None = None) -> str:
    """Verdicts of reviewed games as one line per item, for the prompt."""
    if not GAMES.exists():
        return ""
    lines = []
    for line in GAMES.read_text().splitlines():
        g = json.loads(line)
        if g["game_id"] == exclude_game:
            continue
        for it in g["items"]:
            verdicts = [it["verdict"]] + [x["verdict"] for x in it["incoming"]]
            goods = it.get("kind") == "goods"  # goods values are item specific: no anchor
            if it["t_lo"] > 0 and goods:
                lines.append(f"- '{it['description']}': covered")
            elif it["t_lo"] > 0 and it["t_hi"]:
                lines.append(
                    f"- '{it['description']}': covered, expert value between "
                    f"{it['t_lo']:.0f} and {it['t_hi']:.0f} EUR"
                )
            elif it["t_lo"] > 0:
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
    return "\n".join(lines[-MAX_LESSONS:])


def assess_once(
    case: Case,
    items: list[LineItem],
    policy: str | None = None,
    photos: list[str] = (),
    extra: str = "",
    instructions: str = INSTRUCTIONS,
    model: str | None = None,
    effort: str = "low",
) -> list[ItemAssessment]:
    text = (
        f"POLICY:\n{policy if policy is not None else case.policy}\n\n"
        f"DAMAGE DESCRIPTION:\n{case.description}\n\n"
        f"LINE ITEMS:\n{chr(10).join(i.model_dump_json() for i in items)}\n\n"
        f"{extra}"
        f"MARKET PRICES (gross EUR, trade,item,unit,low,median,high):\n{price_table()}"
    )
    result = structured(
        instructions, text, Assessment, list(photos), effort=effort, label="assess", model=model
    )
    expected = {i.position for i in items}
    returned = [a.position for a in result.items]
    if len(returned) != len(set(returned)) or set(returned) != expected:
        raise ValueError(f"assessment positions {returned}, expected {sorted(expected)}")
    by_pos = {a.position: a for a in result.items}
    return [by_pos[i.position] for i in items]


def lessons_block(exclude_game: int | None = None) -> str:
    text = lessons(exclude_game)
    if not text:
        return ""
    return (
        "VERDICTS OF THE SAME CLAIMS EXPERT ON EARLIER, UNRELATED CLAIMS (same policy style; "
        f"use them to calibrate coverage and price levels):\n{text}\n\n"
    )


def assess(case: Case, items: list[LineItem], exclude_game: int | None = None) -> list[Estimate]:
    extra = lessons_block(exclude_game)
    with ThreadPoolExecutor(RUNS) as ex:
        futures = [ex.submit(assess_once, case, items, extra=extra) for _ in range(RUNS)]
        runs = []
        errors = []
        for future in as_completed(futures):
            try:
                runs.append(future.result())
            except Exception as e:
                errors.append(repr(e))
    if len(runs) < MIN_RUNS:
        raise RuntimeError(f"assessment produced {len(runs)}/{RUNS} valid runs: {errors}")
    last_raw[:] = [[a.model_dump() for a in run] for run in runs]
    return apply_caps(items, aggregate(runs))


def aggregate(runs: list[list[ItemAssessment]]) -> list[Estimate]:
    """Mean p_covered, geometric mean median, sigma widened by the spread between runs."""
    out = []
    for per_item in zip(*runs, strict=True):
        ests = [to_estimate(a) for a in per_item]
        logs = [math.log(e.median) for e in ests if e.median > 0]
        if logs:
            mu = sum(logs) / len(logs)
            between = sum((x - mu) ** 2 for x in logs) / len(logs)
            within = sum(e.sigma**2 for e in ests) / len(ests)
            sigma, median = min(math.sqrt(within + between), SIGMA_MAX), math.exp(mu)
        else:
            median, sigma = 0.0, SIGMA_MAX
        stated = [e.stated_value for e in ests if e.stated_value]
        kinds = [e.kind for e in ests]
        trades = [e.trade for e in ests if e.trade]
        out.append(
            Estimate(
                position=ests[0].position,
                p_covered=sum(e.p_covered for e in ests) / len(ests),
                median=round(median, 2),
                sigma=sigma,
                stated_value=stated[0] if len(stated) * 2 >= len(ests) else None,
                kind=max(set(kinds), key=kinds.count),
                trade=max(set(trades), key=trades.count) if trades else "",
                reasoning=" | ".join(f"p={e.p_covered:.2f} m={e.median:.0f}" for e in ests)
                + " || "
                + ests[0].reasoning,
            )
        )
    return out


# Keyword flags. Only a missing quantity is hard capped. All semantic flags stay as calibration
# metadata because the policy and invoice scope, not a keyword, decide whether they are covered.
ANCILLARY = re.compile(
    r"\b(vehicle|travel|fahrt|anfahrt|shipping|versand|warranty|garantie|liability|haftung|"
    r"administration|bearbeitung|handling)\b",
    re.I,
)
EQUIPMENT = re.compile(r"\b(dryer|fan|trockner|ventilator|lüfter|dehumidifier|entfeuchter)\b", re.I)
DRYING_SERVICE = re.compile(r"\b(room drying|raumtrocknung|trocknung|drying)\b", re.I)
PREVENTIVE = re.compile(r"\b(preventive|precautionary|vorsorglich|vorbeugend)\b", re.I)
CAP = 0.3
HARD_CAP_FLAGS = {"no quantity"}


def flags(items: list[LineItem]) -> dict[int, list[str]]:
    out: dict[int, list[str]] = {i.position: [] for i in items}
    has_drying = any(
        DRYING_SERVICE.search(i.description) and not EQUIPMENT.search(i.description) for i in items
    )
    for i in items:
        d = i.description
        if ANCILLARY.search(d):
            out[i.position].append("ancillary")
        if has_drying and EQUIPMENT.search(d):
            out[i.position].append("duplicate")
        if PREVENTIVE.search(d):
            out[i.position].append("preventive")
        if i.quantity == 0:
            out[i.position].append("no quantity")
    return out


def apply_caps(items: list[LineItem], ests: list[Estimate]) -> list[Estimate]:
    f = flags(items)
    return [
        e.model_copy(
            update={
                "p_covered": min(e.p_covered, CAP),
                "reasoning": f"CAP {f[e.position]} || {e.reasoning}",
            }
        )
        if HARD_CAP_FLAGS.intersection(f.get(e.position, []))
        else e
        for e in ests
    ]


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
        trade=a.trade,
        reasoning=f"[{a.trade}] {a.reasoning}",
    )
