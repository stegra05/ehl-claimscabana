"""Calibrate our price estimates against the t bounds recovered by c2f.review.

For every item of a finished game we know our raw median m and a lower bound t_lo on t
(the highest fair charge anyone made). The mean of log(t_lo / m) per item kind (service or
goods) is a lower bound on our log bias for that kind; we shift every median by it before
pricing. A kind with too few observations gets no shift. The spread of the residuals is a
floor for sigma. Both come from out/games.jsonl, so they improve with every game.
"""

import json
import math
from pathlib import Path

from c2f.models import Estimate

GAMES = Path("out/games.jsonl")
MAX_SHIFT = 0.8
MIN_ITEMS = 5


class Calibration:
    def __init__(self, shifts: dict[str, float] | None = None, sigma_floor: float = 0.0) -> None:
        self.shifts = shifts or {}
        self.sigma_floor = sigma_floor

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
            "sigma_floor": round(self.sigma_floor, 3),
        }


def residuals() -> dict[str, list[float]]:
    """log(t_lo / median) per kind, for every reviewed item with a median and a fair charge."""
    out: dict[str, list[float]] = {}
    if not GAMES.exists():
        return out
    for line in GAMES.read_text().splitlines():
        for it in json.loads(line)["items"]:
            if it["median"] and it["t_lo"] > 0 and not it.get("stated_value"):
                out.setdefault(it.get("kind") or "service", []).append(
                    math.log(it["t_lo"] / it["median"])
                )
    return out


def calibration() -> Calibration:
    groups = residuals()
    shifts = {
        kind: min(max(sum(r) / len(r), 0.0), MAX_SHIFT)
        for kind, r in groups.items()
        if len(r) >= MIN_ITEMS
    }
    centred = [x - shifts.get(kind, 0.0) for kind, r in groups.items() for x in r]
    if not centred:
        return Calibration()
    spread = (sum(x**2 for x in centred) / len(centred)) ** 0.5
    return Calibration(shifts, spread)


if __name__ == "__main__":
    print(calibration().as_dict())
