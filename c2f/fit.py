"""Fit the Opponents model from leaderboard transactions and our own estimates.

For every finished game we know, per line item: our calibrated median estimate m (proxy for
t), every opponent's paid charge a (from transactions where we were the reviewer; rejected
fraud shows as amount 0 and is skipped), and whether opponents accepted our charge (bounds
their limit b). In log space:

  charge residual  = log a_opp - log m           -> charge_bias, charge_sigma
  limit  residual  = log a_ours - log m, observed only through accept/reject: an accept
                     says b_opp >= a_ours, a reject says b_opp < a_ours. We fit limit_bias
                     by matching the observed acceptance rate of our charges at their
                     residual level (probit), keeping limit_sigma at the charge_sigma.

Exponential forgetting over games (docs/math.md section 5) so adapting opponents are tracked.
"""

import json
import math
from pathlib import Path

import numpy as np
from scipy.stats import norm

from c2f import api, calibrate
from c2f.models import Opponents
from c2f.pricing import DEFAULT_OPPONENTS

RUNS = Path("out/runs.jsonl")
FORGET = 0.8
MIN_OBS = 20


def our_estimates() -> dict[int, dict[int, dict]]:
    """Game and position keyed estimate context from the last run record per game."""
    out: dict[int, dict[int, dict]] = {}
    if not RUNS.exists():
        return out
    for line in RUNS.read_text().splitlines():
        rec = json.loads(line)
        if "estimates" in rec:
            out[rec["game_id"]] = {
                e["position"]: {
                    "median": e["median"],
                    "kind": e.get("kind") or "service",
                    "trade": e.get("trade") or "unknown",
                }
                for e in rec["estimates"]
                if e["median"] > 0
            }
    return out


def fit(team: str, games: list[int], default: Opponents = DEFAULT_OPPONENTS) -> Opponents:
    medians = our_estimates()
    cal = calibrate.calibration()
    charge_res, charge_w = [], []
    limit_obs = []  # (residual of our charge, accepted, weight)
    for age, game_id in enumerate(sorted(games, reverse=True)):
        if game_id not in medians:
            continue
        w = FORGET**age
        for tx in api.transactions(game_id, team):
            estimate = medians[game_id].get(tx["line_item_index"])
            if not estimate or tx["amount"] <= 0:
                continue
            r = (
                math.log(tx["amount"])
                - math.log(estimate["median"])
                - cal.shift(estimate["kind"], estimate["trade"])
            )
            if tx["reviewer"] == team:
                charge_res.append(r)
                charge_w.append(w)
            elif tx["issuer"] == team:
                limit_obs.append((r, bool(tx["accepted"]), w))
    if len(charge_res) < MIN_OBS:
        return default
    res, w = np.array(charge_res), np.array(charge_w)
    charge_bias = float(np.average(res, weights=w))
    charge_sigma = float(np.sqrt(np.average((res - charge_bias) ** 2, weights=w)))
    charge_sigma = min(max(charge_sigma, 0.1), 1.0)
    limit_bias = default.limit_bias
    if len(limit_obs) >= MIN_OBS:
        limit_bias = _fit_limit_bias(limit_obs, charge_sigma)
    return Opponents(
        charge_bias=charge_bias,
        charge_sigma=charge_sigma,
        limit_bias=limit_bias,
        limit_sigma=charge_sigma,
    )


def _fit_limit_bias(obs: list[tuple[float, bool, float]], sigma: float) -> float:
    """Maximum likelihood for P(accept | r) = Phi((bias - r) / sigma) over a grid."""
    r = np.array([o[0] for o in obs])
    acc = np.array([o[1] for o in obs])
    w = np.array([o[2] for o in obs])
    grid = np.linspace(-1.0, 1.0, 201)
    p = norm.cdf((grid[:, None] - r[None, :]) / sigma).clip(1e-6, 1 - 1e-6)
    ll = (w * (acc * np.log(p) + (~acc) * np.log(1 - p))).sum(axis=1)
    return float(grid[np.argmax(ll)])


if __name__ == "__main__":
    import sys

    team = sys.argv[1]
    done = [g["id"] for g in api.games() if g["id"] > 0]
    print(fit(team, done).model_dump())
