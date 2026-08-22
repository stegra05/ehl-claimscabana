"""Monte Carlo tournament: how do pricing rules fare against a mixed field?

Run: uv run python -m c2f.simulate
Each team sees a noisy estimate of t (lognormal noise, its own sigma) and may misjudge coverage.
"""

from dataclasses import dataclass

import numpy as np

from c2f.models import Estimate, Opponents
from c2f.strategies import BENCHMARKS, Strategy, model, monte_carlo, uncovered_to_zero

CAP_FACTOR = 4.0


@dataclass
class Team:
    name: str
    sigma: float  # actual estimation noise in log space
    coverage_error: float  # probability of flipping the covered flag
    strategy: Strategy
    sigma_claimed: float | None = None  # what the team believes its noise is; None = calibrated

    def submit(self, est: Estimate) -> tuple[float, float]:
        return self.strategy(est)


def settle(a: float, b: float, t: float) -> tuple[float, float]:
    """Return (issuer income, insurer cost) for one matchup."""
    if a <= t:
        return (a, a) if a <= b else (a, 1.5 * a)
    paid = min(a, CAP_FACTOR * t) if a <= b else 0.0
    return paid, paid


def run(teams: list[Team], rounds: int = 200, items: int = 8, seed: int = 0) -> dict[str, float]:
    rng = np.random.default_rng(seed)
    net = dict.fromkeys((tm.name for tm in teams), 0.0)
    for _ in range(rounds):
        t_true = np.exp(rng.normal(np.log(300), 0.8, items))
        covered = rng.random(items) < 0.75
        t_true = np.where(covered, t_true, 0.0)
        subs = []
        for tm in teams:
            flip = rng.random(items) < tm.coverage_error
            ests = [
                Estimate(
                    position=i,
                    p_covered=float(covered[i] ^ flip[i]),
                    median=float(max(t_true[i], 300.0 * (not covered[i])))
                    * np.exp(rng.normal(0, tm.sigma)),
                    sigma=tm.sigma_claimed or tm.sigma,
                )
                for i in range(items)
            ]
            subs.append([tm.submit(e) for e in ests])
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
