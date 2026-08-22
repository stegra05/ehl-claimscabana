"""Calibrate our price estimates against the t bounds recovered by c2f.review.

For every item of a finished game we know our raw median m and a lower bound t_lo on t
(the highest fair charge anyone made). The mean of log(t_lo / m) is a lower bound on our
log bias; we shift every median by it before pricing. The spread of the residuals is a floor
for sigma. Both come from out/games.jsonl, so they improve with every game.
"""

import json
import math
from pathlib import Path

from c2f.models import Estimate

GAMES = Path("out/games.jsonl")
MAX_SHIFT = 0.8
MIN_ITEMS = 5


class Calibration:
    def __init__(self, shift: float = 0.0, sigma_floor: float = 0.0, n: int = 0) -> None:
        self.shift, self.sigma_floor, self.n = shift, sigma_floor, n

    def apply(self, est: Estimate) -> Estimate:
        if est.stated_value or est.median <= 0:
            return est
        return est.model_copy(
            update={
                "median": round(est.median * math.exp(self.shift), 2),
                "sigma": max(est.sigma, self.sigma_floor),
            }
        )

    def as_dict(self) -> dict:
        return {
            "shift": round(self.shift, 3),
            "sigma_floor": round(self.sigma_floor, 3),
            "n": self.n,
        }


def residuals() -> list[float]:
    """log(t_lo / median) for every reviewed item with a positive median and a fair charge."""
    out = []
    if not GAMES.exists():
        return out
    for line in GAMES.read_text().splitlines():
        for it in json.loads(line)["items"]:
            if it["median"] and it["t_lo"] > 0 and not it.get("stated_value"):
                out.append(math.log(it["t_lo"] / it["median"]))
    return out


def calibration() -> Calibration:
    r = residuals()
    if len(r) < MIN_ITEMS:
        return Calibration()
    shift = min(max(sum(r) / len(r), 0.0), MAX_SHIFT)
    spread = (sum((x - shift) ** 2 for x in r) / len(r)) ** 0.5
    return Calibration(shift, spread, len(r))


if __name__ == "__main__":
    print(calibration().as_dict())
