"""Monte Carlo tournament: how do pricing rules fare against a mixed field?

Run: uv run python -m c2f.simulate
Each team sees a noisy estimate of t (lognormal noise, its own sigma) and a noisy coverage
signal whose strength gives it its own coverage error rate.

Two properties the numbers depend on:

- Every team draws from a stream keyed by its name, so a team's result does not depend on its
  position in the field or on who else is in it. Comparing two policies means swapping one
  team; a shared stream would mix a slot effect into the difference.
- Coverage beliefs are calibrated: `p_covered` is the exact posterior given the signal. The
  live pipeline's probabilities are not (docs/predictions.md), so this is the optimistic case
  for any policy that reasons about coverage doubt instead of thresholding it.
"""

from dataclasses import dataclass
from zlib import crc32

import numpy as np
from scipy.stats import norm

from c2f.models import Estimate, Opponents
from c2f.strategies import BENCHMARKS, Strategy, model, monte_carlo, uncovered_to_zero

CAP_FACTOR = 4.0
COVERED_PRIOR = 0.75


@dataclass
class Team:
    name: str
    sigma: float  # actual estimation noise in log space
    coverage_error: float  # probability its coverage call is wrong; sets the signal strength
    strategy: Strategy
    sigma_claimed: float | None = None  # what the team believes its noise is; None = calibrated

    def submit(self, est: Estimate) -> tuple[float, float]:
        return self.strategy(est)

    def beliefs(
        self, t_true: np.ndarray, covered: np.ndarray, rng: np.random.Generator
    ) -> list[Estimate]:
        """Calibrated coverage posterior and a noisy median, one Estimate per item."""
        # Signal z ~ N(+-m, 1); m is set so that a wrong coverage call has probability
        # coverage_error. Equal variances make the posterior a logistic function of z.
        m = norm.ppf(1 - self.coverage_error)
        z = rng.normal(np.where(covered, m, -m), 1.0)
        prior = np.log(COVERED_PRIOR / (1 - COVERED_PRIOR))
        p_covered = 1 / (1 + np.exp(-(prior + 2 * m * z)))
        noise = np.exp(rng.normal(0, self.sigma, len(t_true)))
        median = np.where(covered, t_true, 300.0) * noise
        return [
            Estimate(
                position=i,
                p_covered=float(p_covered[i]),
                median=float(median[i]),
                sigma=self.sigma_claimed or self.sigma,
            )
            for i in range(len(t_true))
        ]


def settle(a: float, b: float, t: float) -> tuple[float, float]:
    """Return (issuer income, insurer cost) for one matchup."""
    if a <= t:
        return (a, a) if a <= b else (a, 1.5 * a)
    paid = min(a, CAP_FACTOR * t) if a <= b else 0.0
    return paid, paid


def run(teams: list[Team], rounds: int = 200, items: int = 8, seed: int = 0) -> dict[str, float]:
    truth = np.random.default_rng([seed, 0])
    streams = [np.random.default_rng([seed, crc32(tm.name.encode())]) for tm in teams]
    net = dict.fromkeys((tm.name for tm in teams), 0.0)
    for _ in range(rounds):
        t_true = np.exp(truth.normal(np.log(300), 0.8, items))
        covered = truth.random(items) < COVERED_PRIOR
        t_true = np.where(covered, t_true, 0.0)
        subs = []
        for tm, stream in zip(teams, streams, strict=True):
            subs.append([tm.submit(e) for e in tm.beliefs(t_true, covered, stream)])
        for i in range(items):
            for h, issuer in enumerate(teams):
                for j, insurer in enumerate(teams):
                    if h == j:
                        continue
                    income, cost = settle(subs[h][i][0], subs[j][i][1], t_true[i])
                    net[issuer.name] += income
                    net[insurer.name] -= cost
    n_pairs = rounds * items * (len(teams) - 1)
    return {k: v / n_pairs for k, v in net.items()}


TIGHT = Opponents(charge_bias=-0.1, charge_sigma=0.15, limit_bias=-0.1, limit_sigma=0.15)

FAIR_ONLY = Opponents(limit_bias=-1.0, limit_sigma=0.05)  # assume nobody accepts fraud

FIELD = [
    Team("model s=0.10", 0.10, 0.05, uncovered_to_zero(model())),
    Team("model s=0.20", 0.20, 0.05, uncovered_to_zero(model())),
    Team("MC model s=0.20", 0.20, 0.05, uncovered_to_zero(monte_carlo())),
    Team("model s=0.20 tight opp", 0.20, 0.05, uncovered_to_zero(model(TIGHT))),
    Team("model s=0.20 fair only", 0.20, 0.05, uncovered_to_zero(model(FAIR_ONLY))),
    Team("model s=0.20 claims 0.30", 0.20, 0.05, uncovered_to_zero(model()), sigma_claimed=0.30),
    Team("model s=0.20 claims 0.10", 0.20, 0.05, uncovered_to_zero(model()), sigma_claimed=0.10),
    Team("model s=0.30", 0.30, 0.10, uncovered_to_zero(model())),
    *[Team(f"{name} s=0.20", 0.20, 0.05, fn) for name, fn in BENCHMARKS.items()],
    Team("median s=0.40 sloppy", 0.40, 0.20, BENCHMARKS["median"]),
]

if __name__ == "__main__":
    result = run(FIELD)
    print("net per matchup-item (true t has median 300, 25% uncovered)")
    for name, v in sorted(result.items(), key=lambda kv: -kv[1]):
        print(f"{name:24s} {v:8.1f}")
