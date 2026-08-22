"""Monte Carlo tournament: how do pricing rules fare against a mixed field?

Run: uv run python -m c2f.simulate
Each team sees a noisy estimate of t (lognormal noise, its own sigma) and may misjudge coverage.
"""

from dataclasses import dataclass

import numpy as np

from c2f.models import Estimate, Opponents
from c2f.pricing import charge, limit

CAP_FACTOR = 4.0


@dataclass
class Team:
    name: str
    sigma: float  # actual estimation noise in log space
    coverage_error: float  # probability of flipping the covered flag
    rule: str  # "model" | "median" | "greedy" | "timid"
    opp: Opponents | None = None

    def submit(self, est: Estimate) -> tuple[float, float]:
        if not est.covered:
            return 0.0, 0.0
        m = est.median
        if self.rule == "model":
            o = self.opp or Opponents()
            return charge(est, o), limit(est, o)
        if self.rule == "median":
            return m, m
        if self.rule == "greedy":
            return 1.3 * m, 1.2 * m
        if self.rule == "timid":
            return 0.7 * m, 0.7 * m
        raise ValueError(self.rule)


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
                    covered=bool(covered[i] ^ flip[i]),
                    median=float(max(t_true[i], 300.0 * (not covered[i])))
                    * np.exp(rng.normal(0, tm.sigma)),
                    sigma=tm.sigma,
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


FIELD = [
    Team("model s=0.10", 0.10, 0.05, "model"),
    Team("model s=0.20", 0.20, 0.05, "model"),
    Team(
        "model s=0.20 tightopp",
        0.20,
        0.05,
        "model",
        Opponents(charge_bias=-0.1, charge_sigma=0.15, limit_bias=-0.1, limit_sigma=0.15),
    ),
    Team("median s=0.20", 0.20, 0.05, "median"),
    Team("median s=0.30", 0.30, 0.10, "median"),
    Team("greedy s=0.20", 0.20, 0.10, "greedy"),
    Team("timid s=0.20", 0.20, 0.05, "timid"),
    Team("sloppy s=0.40", 0.40, 0.20, "median"),
]

if __name__ == "__main__":
    result = run(FIELD)
    print("net per matchup-item (true t has median 300, 25% uncovered)")
    for name, v in sorted(result.items(), key=lambda kv: -kv[1]):
        print(f"{name:24s} {v:8.1f}")
