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

The spread of the residuals is how far off our medians actually are. It drives the
acceptance limit (c2f/pricing.limit) and, capped at SIGMA_MAX because the charge grid is
fragile at wide sigma, floors the estimate's own sigma. Everything comes from
out/games.jsonl, so it improves with every game.
"""

import json
import math
import statistics
from pathlib import Path

from c2f.assess import SIGMA_MAX, flags
from c2f.models import Estimate, LineItem
from c2f.pricing import DEFAULT_SPREAD

GAMES = Path("out/games.jsonl")
MAX_SHIFT = 0.8
MIN_ITEMS = 5


class Calibration:
    def __init__(
        self, shifts: dict[str, float] | None = None, spread: float = DEFAULT_SPREAD
    ) -> None:
        self.shifts = shifts or {}
        self.spread = spread  # measured log error of our medians, the input to pricing.limit
        self.sigma_floor = min(spread, SIGMA_MAX)

    def shift(self, kind: str) -> float:
        return self.shifts.get(kind, 0.0)

    def apply(self, est: Estimate) -> Estimate:
        if est.stated_value or est.median <= 0:
            return est
        return est.model_copy(
            update={
                "median": round(est.median * math.exp(self.shift(est.kind)), 2),
                "sigma": max(est.sigma, self.sigma_floor),
            }
        )

    def as_dict(self) -> dict:
        return {
            "shifts": {k: round(v, 3) for k, v in self.shifts.items()},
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


def residuals(exclude_game: int | None = None) -> dict[str, list[float]]:
    """Residuals per kind over every reviewed item of every game but exclude_game."""
    out: dict[str, list[float]] = {}
    if not GAMES.exists():
        return out
    for line in GAMES.read_text().splitlines():
        g = json.loads(line)
        if g["game_id"] == exclude_game:
            continue
        for it in g["items"]:
            r = residual(it)
            if r is not None:
                out.setdefault(it.get("kind") or "service", []).append(r)
    return out


def calibration(exclude_game: int | None = None) -> Calibration:
    groups = residuals(exclude_game)
    shifts = {
        kind: max(min(statistics.median(r), MAX_SHIFT), -MAX_SHIFT)
        for kind, r in groups.items()
        if len(r) >= MIN_ITEMS
    }
    centred = [x - shifts.get(kind, 0.0) for kind, r in groups.items() for x in r]
    if not centred:
        return Calibration()
    return Calibration(shifts, (sum(x**2 for x in centred) / len(centred)) ** 0.5)


if __name__ == "__main__":
    print(calibration().as_dict())
