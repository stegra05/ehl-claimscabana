"""Calibrate estimates against fair-value intervals recovered by :mod:`c2f.review`.

The largest proven fair charge is a lower bound on ``t`` and the smallest proven fraudulent
charge is an upper bound. Calibration moves an estimate only when its median falls outside that
interval. Kind shifts provide a prior for narrower trade shifts, which use partial pooling so a
few live observations help without letting one case move a whole category.
"""

import json
import math
from collections import defaultdict
from pathlib import Path

from c2f.models import Estimate

GAMES = Path("out/games.jsonl")
MAX_UP_SHIFT = 0.8
MAX_DOWN_SHIFT = -0.5
MIN_KIND_ITEMS = 5
MIN_TRADE_ITEMS = 2
TRADE_PRIOR_STRENGTH = 4
MAX_SIGMA_FLOOR = 0.3


def _clip_shift(value: float) -> float:
    return min(max(value, MAX_DOWN_SHIFT), MAX_UP_SHIFT)


def _trade_key(kind: str, trade: str) -> str:
    return f"{kind}/{trade}"


class Calibration:
    def __init__(
        self,
        kind_shifts: dict[str, float] | None = None,
        trade_shifts: dict[str, float] | None = None,
        sigma_floor: float = 0.0,
    ) -> None:
        self.kind_shifts = kind_shifts or {}
        self.trade_shifts = trade_shifts or {}
        self.sigma_floor = sigma_floor

    def shift(self, kind: str, trade: str = "unknown") -> float:
        return self.trade_shifts.get(_trade_key(kind, trade), self.kind_shifts.get(kind, 0.0))

    def apply(self, est: Estimate) -> Estimate:
        if est.stated_value or est.median <= 0:
            return est
        return est.model_copy(
            update={
                "median": round(est.median * math.exp(self.shift(est.kind, est.trade)), 2),
                "sigma": max(est.sigma, self.sigma_floor),
            }
        )

    def as_dict(self) -> dict:
        return {
            "kind_shifts": {key: round(value, 3) for key, value in self.kind_shifts.items()},
            "trade_shifts": {key: round(value, 3) for key, value in self.trade_shifts.items()},
            "sigma_floor": round(self.sigma_floor, 3),
        }


def residuals() -> list[dict]:
    """Minimal log correction needed to place each median inside its observed t interval."""
    out = []
    if not GAMES.exists():
        return out
    for line in GAMES.read_text().splitlines():
        for item in json.loads(line)["items"]:
            median = item.get("median") or 0.0
            lower = item.get("t_lo") or 0.0
            upper = item.get("t_hi")
            if median <= 0 or lower <= 0 or item.get("stated_value"):
                continue
            if median < lower:
                residual = math.log(lower / median)
            elif upper is not None and median >= upper:
                residual = math.log(upper / median)
            else:
                residual = 0.0
            out.append(
                {
                    "kind": item.get("kind") or "service",
                    "trade": item.get("trade") or "unknown",
                    "residual": residual,
                }
            )
    return out


def calibration() -> Calibration:
    observations = residuals()
    if not observations:
        return Calibration()

    by_kind = defaultdict(list)
    by_trade = defaultdict(list)
    trade_kind = {}
    for observation in observations:
        kind = observation["kind"]
        trade = observation["trade"]
        residual = observation["residual"]
        by_kind[kind].append(residual)
        if trade != "unknown":
            key = _trade_key(kind, trade)
            by_trade[key].append(residual)
            trade_kind[key] = kind

    kind_shifts = {
        kind: _clip_shift(sum(values) / len(values))
        for kind, values in by_kind.items()
        if len(values) >= MIN_KIND_ITEMS
    }
    trade_shifts = {}
    for key, values in by_trade.items():
        if len(values) < MIN_TRADE_ITEMS:
            continue
        prior = kind_shifts.get(trade_kind[key], 0.0)
        pooled = (TRADE_PRIOR_STRENGTH * prior + sum(values)) / (TRADE_PRIOR_STRENGTH + len(values))
        trade_shifts[key] = _clip_shift(pooled)

    centred = [
        observation["residual"]
        - trade_shifts.get(
            _trade_key(observation["kind"], observation["trade"]),
            kind_shifts.get(observation["kind"], 0.0),
        )
        for observation in observations
    ]
    spread = (sum(value**2 for value in centred) / len(centred)) ** 0.5
    return Calibration(kind_shifts, trade_shifts, min(spread, MAX_SIGMA_FLOOR))


if __name__ == "__main__":
    print(calibration().as_dict())
