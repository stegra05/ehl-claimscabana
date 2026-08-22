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

Exponential forgetting over games (docs/math.md section 6) so adapting opponents are tracked.
"""

import json
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy.stats import norm

from c2f import api, calibrate, hmm
from c2f.models import Opponents

# The cautious prior the fit falls back to when a team has too little evidence.
DEFAULT_OPPONENTS = Opponents()

DATA = Path(__file__).resolve().parent.parent / "data"
RUNS = Path("out/runs.jsonl") if Path("out/runs.jsonl").exists() else DATA / "runs.jsonl"
FORGET = 0.8
MIN_OBS = 20


@dataclass
class GameEvidence:
    game_id: int
    charge_residuals: list[float]
    limit_observations: list[tuple[float, bool]]


def our_estimates() -> dict[int, dict[int, tuple[float, str]]]:
    """game_id -> position -> (raw median, item kind), from the last run per game."""
    out: dict[int, dict[int, tuple[float, str]]] = {}
    if not RUNS.exists():
        return out
    for line in RUNS.read_text().splitlines():
        rec = json.loads(line)
        if "estimates" in rec:
            out[rec["game_id"]] = {
                e["position"]: (e["median"], e.get("kind") or "service")
                for e in rec["estimates"]
                if e["median"] > 0
            }
    return out


def evidence(team: str, games: list[int]) -> list[GameEvidence]:
    """Build independent game observations with one API request per finished game."""
    medians = our_estimates()
    cal = calibrate.calibration()
    out = []
    for game_id in sorted(games):
        if game_id not in medians:
            continue
        charge_res = []
        limit_obs = []
        for tx in api.transactions(game_id, team):
            estimate = medians[game_id].get(tx["line_item_index"])
            if not estimate or tx["amount"] <= 0:
                continue
            median, kind = estimate
            r = math.log(tx["amount"]) - math.log(median) - cal.shift(kind)
            if tx["reviewer"] == team:
                charge_res.append(r)
            elif tx["issuer"] == team:
                limit_obs.append((r, bool(tx["accepted"])))
        out.append(GameEvidence(game_id, charge_res, limit_obs))
    return out


def _pooled(games: list[GameEvidence], default: Opponents) -> Opponents:
    charge_res, charge_w = [], []
    limit_obs = []  # (residual of our charge, accepted, weight)
    for age, game in enumerate(sorted(games, key=lambda g: g.game_id, reverse=True)):
        w = FORGET**age
        charge_res.extend(game.charge_residuals)
        charge_w.extend([w] * len(game.charge_residuals))
        limit_obs.extend((r, accepted, w) for r, accepted in game.limit_observations)
    return _model(charge_res, charge_w, limit_obs, default, MIN_OBS)


def _model(
    charge_res: list[float],
    charge_w: list[float],
    limit_obs: list[tuple[float, bool, float]],
    default: Opponents,
    min_obs: int,
) -> Opponents:
    if len(charge_res) < min_obs:
        return default
    res, w = np.array(charge_res), np.array(charge_w)
    charge_bias = float(np.average(res, weights=w))
    charge_sigma = float(np.sqrt(np.average((res - charge_bias) ** 2, weights=w)))
    charge_sigma = min(max(charge_sigma, 0.1), 1.0)
    limit_bias = default.limit_bias
    if len(limit_obs) >= min_obs:
        limit_bias = _fit_limit_bias(limit_obs, charge_sigma)
    return Opponents(
        charge_bias=charge_bias,
        charge_sigma=charge_sigma,
        limit_bias=limit_bias,
        limit_sigma=charge_sigma,
    )


def fit(team: str, games: list[int], default: Opponents = DEFAULT_OPPONENTS) -> Opponents:
    """Exponentially weighted, single-regime opponent model."""
    return _pooled(evidence(team, games), default)


def fit_hmm(team: str, games: list[int], default: Opponents = DEFAULT_OPPONENTS) -> Opponents:
    """Forecast the next hidden field regime, falling back to the pooled fit when unsupported."""
    game_evidence = evidence(team, games)
    models = []
    for game in game_evidence:
        if len(game.charge_residuals) < MIN_OBS:
            continue
        limit = [(r, accepted, 1.0) for r, accepted in game.limit_observations]
        models.append(
            _model(
                game.charge_residuals,
                [1.0] * len(game.charge_residuals),
                limit,
                default,
                MIN_OBS,
            )
        )
    predicted = hmm.forecast(models) if len(models) >= hmm.MIN_GAMES else None
    return predicted or _pooled(game_evidence, default)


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

    use_hmm = "--hmm" in sys.argv
    team = next((arg for arg in sys.argv[1:] if arg != "--hmm"), None)
    if not team:
        sys.exit("usage: python -m c2f.fit <team> [--hmm]")
    done = [g["id"] for g in api.games() if g["id"] > 0]
    model = fit_hmm(team, done) if use_hmm else fit(team, done)
    print(model.model_dump())
