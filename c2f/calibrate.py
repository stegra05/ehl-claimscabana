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
from dataclasses import dataclass

from c2f.assess import SIGMA_MAX
from c2f.models import Estimate, LineItem
from c2f.paths import games_path
from c2f.pricing import DEFAULT_SPREAD


@dataclass(frozen=True)
class CalibrationConfig:
    """Tunable calibration policy, kept explicit so sparse-data choices are testable."""

    max_shift: float = 0.8
    min_kind_items: int = 5
    min_local_items: int = 3
    shrinkage_items: float = 3.0

    def __post_init__(self) -> None:
        if self.max_shift <= 0:
            raise ValueError("max_shift must be positive")
        if self.min_kind_items < 1 or self.min_local_items < 1:
            raise ValueError("minimum item counts must be positive")
        if self.shrinkage_items < 0:
            raise ValueError("shrinkage_items cannot be negative")


DEFAULT_CONFIG = CalibrationConfig()
# Compatibility aliases for callers that imported the old module constants.
MAX_SHIFT = DEFAULT_CONFIG.max_shift
MIN_ITEMS = DEFAULT_CONFIG.min_kind_items
MIN_TRADE_ITEMS = DEFAULT_CONFIG.min_local_items
SHRINKAGE_K = DEFAULT_CONFIG.shrinkage_items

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
        sample_counts: dict[str, int] | None = None,
    ) -> None:
        self.shifts = shifts or {}
        self.trade_shifts = trade_shifts or {}
        self.unit_shifts = unit_shifts or {}
        self.spread = spread  # measured log error of our medians, the input to pricing.limit
        self.sigma_floor = min(spread, SIGMA_MAX)
        self.sample_counts = sample_counts or {}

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
        factor = math.exp(self.shift(est.kind, est.trade, desc, unit))
        return est.model_copy(
            update={
                "median": round(est.median * factor, 2),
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
            "sample_counts": self.sample_counts,
        }


def residual(it: dict, lo: float | None = None, hi: float | None = None) -> float | None:
    """Midpoint of the observed interval for log(t / median), or the single bound we have.

    t_lo is the highest fair charge anyone made and t_hi the lowest charge rejected as fraud,
    so the residual is censored on whichever side the game left unobserved.
    """
    m = it.get("median")
    if not m or it.get("stated_value"):
        return None
    lo = it["t_lo"] if lo is None else lo
    hi = it["t_hi"] if hi is None else hi
    # Without a positive fair charge, t may be zero. log(t / m) is then undefined and an
    # upper fraud bound cannot distinguish a coverage miss from a low covered price.
    if lo <= 0:
        return None
    if lo > 0 and hi:
        return (math.log(lo / m) + math.log(hi / m)) / 2
    if lo > 0:
        return math.log(lo / m)
    return None


def observed_bounds(game: dict, it: dict) -> tuple[float, float | None]:
    """Rebuild price bounds from opponents so our own bid cannot calibrate our estimator."""
    lo, hi = 0.0, math.inf
    us = game["team"]
    for team, record in game["teams"].items():
        other = record["items"].get(str(it["position"]))
        if team == us or not other or not other.get("a"):
            continue
        if other.get("verdict") == "fair":
            lo = max(lo, other["a"])
        elif other.get("verdict") == "fraud":
            hi = min(hi, other["a"])
    return lo, None if hi == math.inf else hi


def residuals(
    exclude_game: int | None = None,
    before_game: int | None = None,
) -> tuple[dict[str, list[float]], dict[str, list[float]], dict[tuple[str, str], list[float]]]:
    """Residuals per kind, trade and unit, optionally restricted to earlier games."""
    kind_out: dict[str, list[float]] = {}
    trade_out: dict[str, list[float]] = {}
    unit_out: dict[tuple[str, str], list[float]] = {}
    games = games_path()
    if not games.exists():
        return kind_out, trade_out, unit_out
    for line in games.read_text().splitlines():
        g = json.loads(line)
        if g["game_id"] == exclude_game:
            continue
        if before_game is not None and g["game_id"] >= before_game:
            continue
        for it in g["items"]:
            lo, hi = observed_bounds(g, it)
            r = residual(it, lo, hi)
            if r is not None:
                k = it.get("kind") or "service"
                kind_out.setdefault(k, []).append(r)
                tr = infer_trade(it.get("description", ""), it.get("trade", ""))
                if tr:
                    trade_out.setdefault(tr, []).append(r)
                    unit_out.setdefault((tr, unit_class(it.get("unit") or "")), []).append(r)
    return kind_out, trade_out, unit_out


def shrink(
    local: list[float], prior: float, config: CalibrationConfig = DEFAULT_CONFIG
) -> float:
    lam = len(local) / (len(local) + config.shrinkage_items)
    s = lam * statistics.median(local) + (1 - lam) * prior
    return max(min(s, config.max_shift), -config.max_shift)


def calibration(
    exclude_game: int | None = None,
    before_game: int | None = None,
    config: CalibrationConfig = DEFAULT_CONFIG,
) -> Calibration:
    """Point calibration over the reviewed games; the interval-censored fit regressed."""
    groups = (
        residuals(exclude_game)
        if before_game is None
        else residuals(exclude_game, before_game=before_game)
    )
    kind_groups, trade_groups, unit_groups = groups
    kind_shifts = {
        kind: max(min(statistics.median(values), config.max_shift), -config.max_shift)
        for kind, values in kind_groups.items()
        if len(values) >= config.min_kind_items
    }
    trade_shifts = {}
    for trade, values in trade_groups.items():
        if len(values) >= config.min_local_items:
            base_kind = "goods" if trade in ("elektronik", "wertsachen_kunst") else "service"
            trade_shifts[trade] = shrink(values, kind_shifts.get(base_kind, 0.0), config)
    unit_shifts = {
        key: shrink(values, trade_shifts[key[0]], config)
        for key, values in unit_groups.items()
        if len(values) >= config.min_local_items and key[0] in trade_shifts
    }
    centred = [
        value - kind_shifts.get(kind, 0.0)
        for kind, values in kind_groups.items()
        for value in values
    ]
    if not centred:
        return Calibration(sample_counts={"residuals": 0})
    spread = math.sqrt(sum(value * value for value in centred) / len(centred))
    counts = {
        "residuals": len(centred),
        "kinds": len(kind_shifts),
        "trades": len(trade_shifts),
        "trade_units": len(unit_shifts),
    }
    return Calibration(kind_shifts, trade_shifts, unit_shifts, spread, counts)


if __name__ == "__main__":
    print(calibration().as_dict())
