"""Calibrate our price estimates against the t bounds recovered by c2f.review.

For every item of a finished game we know our raw median m, a lower bound t_lo on t (the
highest fair charge anyone made) and an upper bound t_hi (the lowest charge rejected as
fraud). The residual log(t / m) lies in [log(t_lo / m), log(t_hi / m)]; we take the midpoint
when both bounds exist, else the one bound we have. The median residual per item kind
(service or goods) shifts every median of that kind before pricing, in either direction
(game 4 showed goods priced above t). The median, not the mean: two goods items the field
settled near zero (games 7 and 8, effectively coverage misses) pulled the mean goods shift
to -0.26 and that shift then cut a 7000 EUR watch we had already underpriced 5x (game 10).
A kind with too few observations gets no shift.

Finer than the kind: a shift per trade, and per trade and invoice unit. The unit separates
flat rates from hourly and metered lines of the same trade, and they err differently: hourly
lines are priced right (games 1 to 17: residual spread 0.2 around 0), drying flat rates sit
at +0.55 and valuables at +0.8 while their trade shifts were near 0. Each level shrinks
towards the level above it (SHRINKAGE_K pseudo-observations).

The spread of the residuals is how far off our medians actually are. It drives the
acceptance limit (c2f/pricing.limit) and, capped at SIGMA_MAX because the charge grid is
fragile at wide sigma, floors the estimate's own sigma. Everything comes from
out/games.jsonl, so it improves with every game.
"""

import json
import math
import re
import statistics
from pathlib import Path

from c2f.assess import SIGMA_MAX, flags
from c2f.models import Estimate, LineItem
from c2f.pricing import DEFAULT_SPREAD

DATA = Path(__file__).resolve().parent.parent / "data"
GAMES = Path("out/games.jsonl") if Path("out/games.jsonl").exists() else DATA / "games.jsonl"
MAX_SHIFT = 0.8
MIN_ITEMS = 5
MIN_TRADE_ITEMS = 3
SHRINKAGE_K = 3.0

TRADE_PATTERNS = [
    (
        "wertsachen_kunst",
        re.compile(
            r"\b(gemälde|gemaelde|kunst\w*|painting|artwork|uhr|watch|jewel\w*|schmuck|"
            r"ring|kette|sunglasses|handbag|wallet|suitcase|designer|luxury)\b",
            re.I,
        ),
    ),
    ("trocknung", re.compile(r"trockn|feucht|dry|moist|entfeucht", re.I)),
    ("reinigung", re.compile(r"reinig|clean|wisch|abwisch|spülung", re.I)),
    (
        "bodenleger",
        re.compile(r"sockel|skirt|boden|floor|laminat|parkett|teppich|estrich|fliese", re.I),
    ),
    ("maler", re.compile(r"maler|streich|lackier|tapet|spachtel|anstrich|putz|plaster", re.I)),
    (
        "sanitaer",
        re.compile(
            r"sanitär|sanitaer|rohr|pipe|leak|abfluss|hahn|ventil|armatur|wc|klo|"
            r"spülkasten|leitung|kupfer|fitting",
            re.I,
        ),
    ),
    ("dachdecker", re.compile(r"dach|roof|ziegel|baum|tree|ast|sturmholz", re.I)),
    (
        "elektronik",
        re.compile(
            r"tv|speaker|lautsprech|elektron|gerät|device|klima|camera|laptop|phone|tablet|soundbar",
            re.I,
        ),
    ),
    (
        "kfz",
        re.compile(r"kfz|auto|stoßstange|stossstange|kotflügel|scheibe|spiegel|karosserie", re.I),
    ),
]

KNOWN_TRADES = {
    "maler",
    "bodenleger",
    "sanitaer",
    "sanitär",
    "trocknung",
    "reinigung",
    "dachdecker",
    "schreiner",
    "elektronik",
    "kfz",
    "wertsachen",
    "wertsachen_kunst",
    "restaurierung",
}


UNITS = {
    "m2": re.compile(r"^(m2|m²|qm|sqm)$"),
    "h": re.compile(r"^(h|hrs?|std|stunden?|hours?)$"),
    "psch": re.compile(r"^(psch|pauschal(e)?|flat( rate)?|lump sum)$"),
    "stk": re.compile(r"^(stk|st|pcs?|pieces?|units?)$"),
    "day": re.compile(r"^(tag|tage|days?)$"),
    "m": re.compile(r"^(m|lfm|rm)$"),
}


def unit_class(unit: str) -> str:
    u = unit.strip().lower()
    for name, pattern in UNITS.items():
        if pattern.match(u):
            return name
    return u


def infer_trade(desc: str = "", trade: str = "") -> str:
    if trade:
        tr = trade.lower()
        if tr in KNOWN_TRADES:
            if tr in ("wertsachen", "restaurierung"):
                return "wertsachen_kunst"
            return tr
    for name, pattern in TRADE_PATTERNS:
        if pattern.search(desc):
            return name
    return ""


class Calibration:
    def __init__(
        self,
        shifts: dict[str, float] | None = None,
        trade_shifts: dict[str, float] | None = None,
        unit_shifts: dict[tuple[str, str], float] | None = None,
        spread: float = DEFAULT_SPREAD,
    ) -> None:
        self.shifts = shifts or {}
        self.trade_shifts = trade_shifts or {}
        self.unit_shifts = unit_shifts or {}
        self.spread = spread  # measured log error of our medians, the input to pricing.limit
        self.sigma_floor = min(spread, SIGMA_MAX)

    def shift(self, kind: str, trade: str = "", description: str = "", unit: str = "") -> float:
        tr = infer_trade(description, trade)
        if tr and (tr, unit_class(unit)) in self.unit_shifts:
            return self.unit_shifts[tr, unit_class(unit)]
        if tr and tr in self.trade_shifts:
            return self.trade_shifts[tr]
        return self.shifts.get(kind, 0.0)

    def apply(self, est: Estimate, item: LineItem | None = None) -> Estimate:
        """Shift the median, floor sigma and normalise the trade to the bucket name."""
        desc, unit = (item.description, item.unit) if item else ("", "")
        trade = infer_trade(desc, est.trade) or est.trade
        if est.stated_value or est.median <= 0:
            return est.model_copy(update={"trade": trade})
        s = self.shift(est.kind, est.trade, desc, unit)
        return est.model_copy(
            update={
                "median": round(est.median * math.exp(s), 2),
                "sigma": max(est.sigma, self.sigma_floor),
                "trade": trade,
            }
        )

    def as_dict(self) -> dict:
        return {
            "shifts": {k: round(v, 3) for k, v in self.shifts.items()},
            "trade_shifts": {k: round(v, 3) for k, v in self.trade_shifts.items()},
            "unit_shifts": {f"{t}/{u}": round(v, 3) for (t, u), v in self.unit_shifts.items()},
            "spread": round(self.spread, 3),
            "sigma_floor": round(self.sigma_floor, 3),
        }


def residual(it: dict) -> float | None:
    """Best point estimate of log(t / median) for one reviewed item, None if unusable."""
    m = it.get("median")
    if not m or it.get("stated_value"):
        return None
    lo, hi = it["t_lo"], it["t_hi"]
    # a fraud verdict on an item nobody gets paid for is a coverage error, not a price error
    item = LineItem(position=it["position"], description=it["description"], quantity=1, unit="")
    if lo == 0 and (flags([item])[it["position"]] or (hi is not None and hi <= 50)):
        return None
    if lo > 0 and hi:
        return math.log(math.sqrt(lo * hi) / m)
    if lo > 0:
        return math.log(lo / m)
    if hi and it["verdict"] == "fraud":
        return math.log(hi / m)  # we charged above t: the bound is on our own price
    return None


Medians = dict[tuple[int, int], Estimate]  # (game, position) -> another assessment's estimate


def residuals(
    exclude_game: int | None = None,
    medians: Medians | None = None,
    games: list[dict] | None = None,
) -> tuple[dict[str, list[float]], dict[str, list[float]], dict[tuple[str, str], list[float]]]:
    """Residuals per kind, trade and trade x unit over every reviewed game but exclude_game.

    `medians` replaces the live run's estimates with another assessment's (the bench
    calibrates every variant on its own errors: residuals of the live prompt applied to a
    different prompt double count whatever that prompt already fixed).

    `games` replaces the reviewed history on disk with an explicit prefix, so the walk-forward
    lab (c2f/policy_lab.py) fits game g on games before g through this same rule.
    """
    kind_out: dict[str, list[float]] = {}
    trade_out: dict[str, list[float]] = {}
    unit_out: dict[tuple[str, str], list[float]] = {}
    if games is None:
        if not GAMES.exists():
            return kind_out, trade_out, unit_out
        games = [json.loads(line) for line in GAMES.read_text().splitlines()]
    for g in games:
        if g["game_id"] == exclude_game:
            continue
        for it in g["items"]:
            if medians is not None:
                e = medians.get((g["game_id"], it["position"]))
                if e is None:
                    continue
                it = {
                    **it,
                    "median": e.median,
                    "stated_value": e.stated_value,
                    "kind": e.kind,
                    "trade": e.trade,
                }
            r = residual(it)
            if r is not None:
                k = it.get("kind") or "service"
                kind_out.setdefault(k, []).append(r)
                tr = infer_trade(it.get("description", ""), it.get("trade", ""))
                if tr:
                    trade_out.setdefault(tr, []).append(r)
                    unit_out.setdefault((tr, unit_class(it.get("unit") or "")), []).append(r)
    return kind_out, trade_out, unit_out


def shrink(local: list[float], prior: float) -> float:
    lam = len(local) / (len(local) + SHRINKAGE_K)
    s = lam * statistics.median(local) + (1 - lam) * prior
    return max(min(s, MAX_SHIFT), -MAX_SHIFT)


def calibration(
    exclude_game: int | None = None,
    medians: Medians | None = None,
    games: list[dict] | None = None,
) -> Calibration:
    kind_groups, trade_groups, unit_groups = residuals(exclude_game, medians, games)
    kind_shifts = {
        kind: max(min(statistics.median(r), MAX_SHIFT), -MAX_SHIFT)
        for kind, r in kind_groups.items()
        if len(r) >= MIN_ITEMS
    }
    trade_shifts = {}
    for tr, r in trade_groups.items():
        if len(r) >= MIN_TRADE_ITEMS:
            base_kind = "goods" if tr in ("elektronik", "wertsachen_kunst") else "service"
            trade_shifts[tr] = shrink(r, kind_shifts.get(base_kind, 0.0))
    unit_shifts = {
        key: shrink(r, trade_shifts[key[0]])
        for key, r in unit_groups.items()
        if len(r) >= MIN_TRADE_ITEMS and key[0] in trade_shifts
    }

    centred = [x - kind_shifts.get(kind, 0.0) for kind, r in kind_groups.items() for x in r]
    if not centred:
        return Calibration()
    spread = (sum(x**2 for x in centred) / len(centred)) ** 0.5
    return Calibration(kind_shifts, trade_shifts, unit_shifts, spread)


if __name__ == "__main__":
    print(calibration().as_dict())
