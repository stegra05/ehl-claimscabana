"""Assessment: coverage and fair gross price per line item, combined into Estimates.

Four blind voices in parallel: three Gemini calls with the price table as low/high ranges
and one GPT-5.6 Luna call without the table, aggregated by the median in log space. With the
table's median column the Gemini calls anchored on it and repeated one another's mistakes
(games 1 to 17: when all three agreed within 5% the median error was larger than when they
disagreed); Luna prices services near the expert but goods high, and the median damps either
outlier. Bench over 17 games: +24% net against three Gemini with the full table
(docs/bench.md). Luna is slow on output tokens, so it answers a lean schema without
reasoning and the aggregation goes ahead with the Gemini voices once the deadline passes.
The prompt carries the expert's own earlier verdicts twice over: the three most similar past
verdicts attached to each invoice line (c2f/recall.py) and the tail of the verdict log for
general calibration. Reference material (policy, price table) comes first and the invoice with
its evidence last, which is worth 11k of settled money over putting it in the middle
(c2f/bench.py). No photo. Keyword caps catch ancillary fees and duplicate equipment the expert
never pays.
"""

import csv
import json
import math
import re
import statistics
from concurrent.futures import ThreadPoolExecutor, TimeoutError, as_completed
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from c2f import recall
from c2f.llm import structured
from c2f.models import Case, Estimate, LineItem
from c2f.paths import games_path
from c2f.pricing import CHARGE_MIN_P_COVERED

PRICES = Path(__file__).resolve().parent.parent / "data" / "prices.csv"
GEMINI_RUNS = 3
LUNA_MODEL = "gpt-5.6-luna"
LUNA_RUNS = 1
LUNA_EFFORT = "none"
DEADLINE = 15.0  # seconds; voices still running after that are dropped
MIN_RUNS = 2
MAX_LESSONS = 40
# Calibration must only consume outcomes produced by this assessment prompt. A prompt change
# changes the estimator's residual distribution, so old outcomes no longer measure its spread.
ASSESSMENT_VERSION = "line-recall-v1"
# Reference material (policy, price table) first and the invoice with its evidence last:
# the policy is 56,000 characters and what the voices must act on belongs at the end of it.
ITEMS_LAST = True

# How the voices collapse into one price; the derivation and the settled money are in
# `point_estimate`. Both thresholds sit on a flat plateau (1.2 to 1.6 above the cutoff, 2.0 to
# 3.0 below it), so they are stated at its middle rather than at a fitted optimum.
ESCALATE_ABOVE = 1.4  # voice max / min that escalates a line worth ESCALATE_CUTOFF or more
ESCALATE_BELOW = 2.0  # the same threshold for a cheaper line
ESCALATE_CUTOFF = 600.0
ESCALATE_KEEP = 2  # how many of the highest voices the escalated estimate averages
# Agreement on a cheap line is agreement on a table row: trim it back under t.
TRIM_BELOW = 100.0
TRIM_AGREEMENT = 1.2
TRIM_MULT = 0.85

# LLM intervals are overconfident (docs/research.md); widen them and never go below a floor.
SIGMA_INFLATION = 1.0
SIGMA_MIN = 0.2
SIGMA_MAX = 0.5
Z90 = 1.2816  # 10% / 90% quantiles of a normal

last_raw: list[dict] = []  # per voice: model and the LLM's own numbers of the last assessment

CapKind = Literal["none", "per_item_sublimit", "agreed_value", "sum_insured", "other"]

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
   value, deductible) and any value stated in the description (if the description says the
   item was worth 420 EUR, the expert accepts exactly 420: return it as stated_value).
   Otherwise stated_value is null and
   use customary German market prices 2026; treat the price table as raw market data.
   Stolen or destroyed personal valuables (watches, jewellery, phones, bikes, bags) are paid
   at the replacement value of the item that was actually lost. When no brand, model or
   price is given, the wording of the description is the only price signal: "expensive",
   "luxury", "designer", "premium", "high-end" mean the luxury tier of the price table,
   not an average item (an "expensive watch" taken in an armed robbery is a 5000 to 10000
   EUR watch; when in doubt between tiers take the lower one). The price fields always
   carry the full replacement value of what was lost, never discounted for betterment,
   depreciation or a policy sub-limit; a ceiling the policy applies belongs in the cap
   fields, not in the price.
3. cap_kind and cap_amount: the monetary ceiling the policy applies to this line item, so
   that the expert pays min(fair value, ceiling). cap_kind is "per_item_sublimit" when the
   item falls in a class for which the policy states a per-item or per-class sub-limit
   (e.g. valuables such as jewellery and watches, or cash) and no schedule or agreed value
   for it is mentioned; "agreed_value" when a valuables schedule, an agreed value or a
   valuation certificate for the item is mentioned (it replaces the sub-limit);
   "sum_insured" when only the sum insured or a head-of-cost limit bounds it; "other" for
   any other stated ceiling; "none" otherwise. cap_amount is that ceiling as a gross EUR
   total for the line item when the documents state the number; null when they show a
   placeholder such as [amount] or no number at all.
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
        "outright (e.g. 'worth 420 Euros'), else null; a policy ceiling goes into cap_amount"
    )
    cap_kind: CapKind = Field(
        description="the monetary ceiling the policy applies to this line: per_item_sublimit "
        "for a class with a per-item or per-class sub-limit and no schedule or agreed value; "
        "agreed_value when a valuables schedule, agreed value or valuation certificate for "
        "the item is mentioned; sum_insured when only the sum insured or a head-of-cost limit "
        "bounds it; other for any other stated ceiling; none otherwise"
    )
    cap_amount: float | None = Field(
        description="that ceiling as a gross EUR total for the line item when the documents "
        "state the number; null when they show a placeholder or no number"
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


class LeanItemAssessment(BaseModel):
    """The same judgement with a one-line reason: output tokens are what make Luna slow."""

    position: int = Field(ge=1)
    p_covered: float = Field(ge=0, le=1)
    price_p10: float = Field(ge=0)
    price_median: float = Field(ge=0)
    price_p90: float = Field(ge=0)
    stated_value: float | None
    cap_kind: CapKind
    cap_amount: float | None
    kind: Literal["service", "goods"]
    reason: str = Field(description="at most eight words")


class LeanAssessment(BaseModel):
    items: list[LeanItemAssessment]

    def full(self) -> "Assessment":
        return Assessment(
            items=[
                ItemAssessment(**a.model_dump(exclude={"reason"}), trade="", reasoning=a.reason)
                for a in self.items
            ]
        )


def price_ranges() -> str:
    """The price table as low/high only: the median column anchored the voices onto one
    another's mistakes, so it is dropped (see the module docstring)."""
    with PRICES.open() as f:
        return "\n".join(f"{r[0]},{r[1]},{r[2]},{r[3]},{r[5]}" for r in csv.reader(f))


def lessons(before: int | None = None) -> str:
    """Verdicts of reviewed games as one line per item, for the prompt."""
    games = games_path()
    if not games.exists():
        return ""
    lines = []
    for line in games.read_text().splitlines():
        game = json.loads(line)
        if before is not None and game["game_id"] >= before:
            continue
        for it in game["items"]:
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
    extra: str = "",
    model: str | None = None,
    effort: str = "low",
    prices: bool = True,
    lean: bool = False,
    items_last: bool = ITEMS_LAST,
) -> list[ItemAssessment]:
    """One voice. `prices` attaches the market ranges, `lean` asks for the short schema."""
    policy = f"POLICY:\n{case.policy}\n\n"
    market = ""
    if prices:
        market = (
            "MARKET PRICE RANGES (gross EUR, trade,item,unit,low,high; the low end is a bargain "
            "offer, a claims expert accepts customary invoice levels up to the high end):\n"
            f"{price_ranges()}\n\n"
        )
    task = (
        f"DAMAGE DESCRIPTION:\n{case.description}\n\n"
        f"LINE ITEMS:\n{chr(10).join(i.model_dump_json() for i in items)}\n\n"
        f"{extra}"
    )
    # New prompt: reference first, task last. Benchmark baseline: reproduce the old order
    # exactly, with policy first, task in the middle and the market table last.
    text = policy + market + task if items_last else policy + task + market
    schema = LeanAssessment if lean else Assessment
    result = structured(INSTRUCTIONS, text, schema, [], effort=effort, label="assess", model=model)
    if lean:
        result = result.full()
    expected = {i.position for i in items}
    returned = [a.position for a in result.items]
    if len(returned) != len(set(returned)) or set(returned) != expected:
        raise ValueError(f"assessment positions {returned}, expected {sorted(expected)}")
    by_pos = {a.position: a for a in result.items}
    return [by_pos[i.position] for i in items]


def lessons_block(before: int | None = None) -> str:
    text = lessons(before)
    if not text:
        return ""
    return (
        "VERDICTS OF THE SAME CLAIMS EXPERT ON EARLIER, UNRELATED CLAIMS (same policy style; "
        f"use them to calibrate coverage and price levels):\n{text}\n\n"
    )


def assess(case: Case, items: list[LineItem], before: int | None = None) -> list[Estimate]:
    """`before` limits the retrieved verdicts to games strictly older, for the offline bench."""
    return voices(case, items, recall.block(items, before) + lessons_block(before), ITEMS_LAST)


def voices(
    case: Case, items: list[LineItem], extra: str, items_last: bool = ITEMS_LAST
) -> list[Estimate]:
    """The four-voice fan-out. c2f/bench.py calls it with its own prompt blocks and order."""
    ex = ThreadPoolExecutor(GEMINI_RUNS + LUNA_RUNS)
    futures = {
        ex.submit(assess_once, case, items, extra=extra, items_last=items_last): "gemini"
        for _ in range(GEMINI_RUNS)
    }
    for _ in range(LUNA_RUNS):
        f = ex.submit(
            assess_once,
            case,
            items,
            extra=extra,
            items_last=items_last,
            model=LUNA_MODEL,
            effort=LUNA_EFFORT,
            prices=False,
            lean=True,
        )
        futures[f] = LUNA_MODEL
    # no context manager: shutdown must not wait for a voice that missed the deadline
    ex.shutdown(wait=False)
    runs, raw, errors = [], [], []
    try:
        for future in as_completed(futures, timeout=DEADLINE):
            try:
                run = future.result()
            except Exception as e:
                errors.append(f"{futures[future]}: {e!r}")
                continue
            runs.append(run)
            raw.append({"model": futures[future], "items": [a.model_dump() for a in run]})
    except TimeoutError:
        late = [name for f, name in futures.items() if not f.done()]
        errors.append(f"dropped after {DEADLINE:.0f} s: {late}")
        print(f"assessment deadline: dropped {late}")
    if len(runs) < MIN_RUNS:
        raise RuntimeError(f"assessment produced {len(runs)}/{len(futures)} valid runs: {errors}")
    last_raw[:] = raw
    return apply_caps(items, aggregate(runs))


def point_estimate(prices: list[float], p_covered: float = 1.0) -> float:
    """The one number the charge rule multiplies: how the voice medians collapse into a price.

    The plain median of four log medians cannot use the fourth voice. Three of the four are
    Gemini calls that share a prompt and a price table, so the median of four is the geometric
    mean of the two middle Gemini values and the blind Luna call only ever displaces one of
    them downwards. Where the voices agree that costs nothing. Where they disagree it throws
    away the only independent opinion, and on the lines we lose that opinion is the one the
    expert turns out to agree with: game 62 position 1 was priced 1,425 / 3,500 / 3,500 /
    13,000, we sent 3,500 and the expert paid at least 8,505.

    So the estimate escalates onto the two highest voices when they disagree, with a lower
    threshold on expensive lines because that is where the shrinkage is: the geometric mean of
    a / t_mid over games 54 to 78 runs 1.70 below 60 EUR, 0.80 in the 60 to 200 band, 0.79 from
    200 to 600 and 0.52 above it. Symmetrically, tightly agreeing voices on a cheap covered line
    are agreeing on a table row rather than on evidence, and there the charge sits well above t,
    so it is trimmed. The trim is gated on coverage: below the gate t = 0 by assumption, every
    charge is fraud by construction and there is no threshold to stay under.

    Settled walk-forward with `c2f.backtest` through `c2f.price_sweep`, on the shift-free games:

        window   baseline   with this rule      delta   slope
        54-65      47,686          116,819    +69,133   0.83 -> 0.90
        66-78     178,301          200,411    +22,110   0.79 -> 0.85
        54-82     269,825          362,402    +92,576   0.79 -> 0.86

    With fraud income forced to zero, so only charges at or below t earn anything, the same
    three are +66,479, +20,377 and +88,181: the result does not rest on the modelled part of
    the settlement.

    Three things this does NOT show, all of which an earlier draft of this docstring overstated.

    First, the total is a tail. One line, game 62 position 1, is 56% of it. The honest
    out-of-sample figure is the +22,110 on games 66 to 78, the half of the window without that
    line, which is about +1,700 a game. Leave one game out over games 54 to 81 nets +90,544 and
    picks an escalating rule in 27 of 27 folds, so the direction is not in doubt; the magnitude
    is. Per-game median effect is 0, twelve games improve, and the games it makes worse sum to
    about -7,400.

    Second, the shrinkage is not what separates us from the leader. Above 600 EUR error404 sits
    at 0.54 against our 0.52, statistically the same. Where we actually differ is the 60 to 200
    band (0.80 against 0.93) and, more to the point, single badly estimated lines: games 68
    position 1 (275 against their 1,247), 69 position 1 (450 against 966) and 71 position 9 (60
    against 558) are mid and cheap lines where the point estimate was several times too low.
    That is estimation accuracy, not slope.

    Third, the slope is a statistic about a proxy. It is measured on the 184 of 312 items with a
    proven t_lo, while all 312 count in the money, and on the expensive end roughly three
    quarters of those have no upper bound so their t_mid is a constant times a lower bound. The
    true shrinkage at the top is therefore worse than 0.52, and the slope moves in the right
    direction here without being the mechanism: the power-transform candidates in
    `c2f.price_sweep` reach slopes of 0.87 to 1.05 and lose between 31,000 and 137,000.

    What does not work, all settled the same way: a flat multiple at any level, the plain maximum
    of the voices, Luna alone, the Gemini median alone, and the power transform above.
    """
    if not prices:
        return 0.0
    middle = math.exp(statistics.median(math.log(p) for p in prices))
    spread = max(prices) / min(prices)
    # The two tests are ratios, not log differences: on an item priced 25 / 25 / 25 / 30 the
    # spread is exactly the agreement threshold, and the two forms round that boundary opposite
    # ways. Comparing the ratio is the form the backtest settled.
    if spread >= (ESCALATE_ABOVE if middle >= ESCALATE_CUTOFF else ESCALATE_BELOW):
        return math.exp(sum(math.log(p) for p in sorted(prices)[-ESCALATE_KEEP:]) / ESCALATE_KEEP)
    # The trim only makes sense above the coverage gate. Below it we believe t = 0, so every
    # charge is fraud by construction and there is no threshold to stay under: trimming would
    # just take 15% off a free bet. Gated this way it is also worth slightly more (+92,576
    # against +92,393 over games 54 to 82).
    if p_covered >= CHARGE_MIN_P_COVERED and middle < TRIM_BELOW and spread <= TRIM_AGREEMENT:
        return middle * TRIM_MULT
    return middle


def aggregate(runs: list[list[ItemAssessment]]) -> list[Estimate]:
    """Mean p_covered, `point_estimate` of the medians in log space, sigma widened by spread."""
    out = []
    for per_item in zip(*runs, strict=True):
        ests = [to_estimate(a) for a in per_item]
        p_covered = sum(e.p_covered for e in ests) / len(ests)
        logs = [math.log(e.median) for e in ests if e.median > 0]
        if logs:
            # The dispersion stays measured around the voices' own centre, not around the
            # escalated point: it describes how far apart the voices are, which is what the
            # limit rule needs, and it is what the backtest above settled.
            centre = statistics.median(logs)
            between = sum((x - centre) ** 2 for x in logs) / len(logs)
            within = sum(e.sigma**2 for e in ests) / len(ests)
            sigma = min(math.sqrt(within + between), SIGMA_MAX)
            median = point_estimate([e.median for e in ests if e.median > 0], p_covered)
        else:
            median, sigma = 0.0, SIGMA_MAX
        stated = [e.stated_value for e in ests if e.stated_value]
        cap_kinds = [e.cap_kind for e in ests]
        cap_kind = max(set(cap_kinds), key=cap_kinds.count)
        caps = [e.cap for e in ests if e.cap]
        kinds = [e.kind for e in ests]
        trades = [e.trade for e in ests if e.trade]
        out.append(
            Estimate(
                position=ests[0].position,
                p_covered=p_covered,
                median=round(median, 2),
                sigma=sigma,
                stated_value=stated[0] if len(stated) * 2 >= len(ests) else None,
                cap_kind=cap_kind if cap_kinds.count(cap_kind) * 2 > len(ests) else "none",
                cap=round(statistics.median(caps), 2) if len(caps) * 2 >= len(ests) else None,
                kind=max(set(kinds), key=kinds.count),
                trade=max(set(trades), key=trades.count) if trades else "",
                reasoning=" | ".join(voice_summary(e) for e in ests) + " || " + ests[0].reasoning,
            )
        )
    return out


def voice_summary(e: Estimate) -> str:
    text = f"p={e.p_covered:.2f} m={e.median:.0f}"
    if e.cap_kind != "none":
        text += f" cap={e.cap_kind}" + (f":{e.cap:.0f}" if e.cap else "")
    return text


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
        cap_kind=a.cap_kind,
        cap=a.cap_amount if a.cap_amount and a.cap_amount > 0 else None,
        kind=a.kind,
        trade=a.trade,
        reasoning=f"[{a.trade}] {a.reasoning}",
    )
