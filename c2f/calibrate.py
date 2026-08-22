"""Measure how far off our price estimates are, from the t bounds c2f.review recovered.

For every item of a finished game we know our raw median m, a lower bound t_lo on t (the
highest fair charge anyone made) and an upper bound t_hi (the lowest charge rejected as
fraud). The residual log(t / m) lies in [log(t_lo / m), log(t_hi / m)]; we take the midpoint
when both bounds exist, else the one bound we have.

The spread of those residuals is the one number that survives: it drives the acceptance limit
(c2f/pricing.limit) and, capped at SIGMA_MAX because the charge grid is fragile at wide sigma,
floors the estimate's own sigma. Everything comes from out/games.jsonl, so it improves with
every game.

The median residual per kind, trade and trade x unit used to shift every median before
pricing, and no longer does (decision 59). That shift paid while the voices had structural
blind spots a bucket could name: drying flat rates sat at +0.55 and valuables at +0.8. Once
c2f/recall.py put the expert's own earlier verdicts next to each line, the biases collapsed
into the band -0.00 to +0.15 while the spread of the residuals stayed at 0.68, so a group
shift moves an item by less than the noise it adds. Re-fitted on the retrieval prompt's own
medians it costs 78502 EUR over 35 replayed games, and 64577 even when it is fitted against
t_lo rather than the midpoint, which is the target the money actually rewards.

The trade normalisation stays: it is the bucket key for the per-item submission log and for
the reviewer feedback.
"""

import json
import math
import re

from c2f.assess import SIGMA_MAX, flags
from c2f.models import Estimate, LineItem
from c2f.paths import games_path
from c2f.pricing import DEFAULT_SPREAD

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
    def __init__(self, spread: float = DEFAULT_SPREAD) -> None:
        self.spread = spread  # measured log error of our medians, the input to pricing.limit
        self.sigma_floor = min(spread, SIGMA_MAX)

    def apply(self, est: Estimate, item: LineItem | None = None) -> Estimate:
        """Floor sigma at the measured spread and normalise the trade to the bucket name."""
        desc = item.description if item else ""
        trade = infer_trade(desc, est.trade) or est.trade
        if est.stated_value or est.median <= 0:
            return est.model_copy(update={"trade": trade})
        return est.model_copy(
            update={"sigma": max(est.sigma, self.sigma_floor), "trade": trade}
        )

    def as_dict(self) -> dict:
        return {"spread": round(self.spread, 3), "sigma_floor": round(self.sigma_floor, 3)}


def residual(it: dict) -> float | None:
    """Midpoint of the observed interval for log(t / median), or the single bound we have.

    t_lo is the highest fair charge anyone made and t_hi the lowest charge rejected as fraud,
    so the residual is censored on whichever side the game left unobserved.
    """
    m = it.get("median")
    if not m or it.get("stated_value"):
        return None
    lo, hi = it["t_lo"], it["t_hi"]
    # a fraud verdict on an item nobody gets paid for is a coverage error, not a price error
    item = LineItem(position=it["position"], description=it["description"], quantity=1, unit="")
    if lo == 0 and (flags([item])[it["position"]] or (hi is not None and hi <= 50)):
        return None
    if lo > 0 and hi:
        return (math.log(lo / m) + math.log(hi / m)) / 2
    if lo > 0:
        return math.log(lo / m)
    if hi and it["verdict"] == "fraud":
        return math.log(hi / m)
    return None


def residuals(exclude_game: int | None = None) -> list[float]:
    """Residuals over every reviewed game but exclude_game."""
    out: list[float] = []
    games = games_path()
    if not games.exists():
        return out
    for line in games.read_text().splitlines():
        g = json.loads(line)
        if g["game_id"] == exclude_game:
            continue
        for it in g["items"]:
            r = residual(it)
            if r is not None:
                out.append(r)
    return out


def calibration(exclude_game: int | None = None) -> Calibration:
    """How far off our medians are, over the reviewed games."""
    values = residuals(exclude_game)
    if not values:
        return Calibration()
    return Calibration(math.sqrt(sum(v * v for v in values) / len(values)))


if __name__ == "__main__":
    print(calibration().as_dict())
