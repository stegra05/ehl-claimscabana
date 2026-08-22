"""What our acceptance limit b costs, and what any b could have cost.

Replays every incoming charge in data/games.jsonl against a candidate b. Each charge is
known fair or fraud (c2f/review.py recovered the verdict), so the insurer-side cost of any
limit is exact:

    a <= b   accepted, we pay a
    a >  b   rejected. Fair charge: we pay 1.5a (wrongful-reject penalty). Fraud: we pay 0.

Cross-checked against review.py's own penalty_cost / wrong_accept_cost totals.

Three references are printed, and the gap between them is the point:

  actual   the b we really submitted
  tuned    the best (REJECT_BELOW, spread) for c2f.pricing.limit's current rule shape
  oracle   the best possible b per item, chosen with hindsight. No rule reaches this; it
           bounds what ANY b rule could achieve.

286 fraud charges nobody paid carry amount 0, so their `a` is invisible in team-scoped rows
and they are excluded. That biases the replay IN FAVOUR of a loose b, so a loose b losing
here is a real result, not an artefact.

  uv run python scripts/sweep_limit.py
"""

import json
from pathlib import Path

import numpy as np
from scipy.stats import norm

GAMES = Path("data/games.jsonl")


def load() -> list[tuple[dict, list[tuple[float, bool]]]]:
    out = []
    for line in GAMES.read_text().splitlines():
        for item in json.loads(line)["items"]:
            inc = [
                (x["a"], x["verdict"] == "fair") for x in item["incoming"] if x.get("a") is not None
            ]
            if inc:
                out.append((item, inc))
    return out


def cost(b: float, inc: list[tuple[float, bool]]) -> float:
    return sum(a if a <= b else (1.5 * a if fair else 0.0) for a, fair in inc)


def limit(item: dict, reject_below: float, spread: float) -> float:
    """c2f.pricing.limit with both knobs exposed."""
    if item.get("stated_value"):
        return item["stated_value"] * 1.01
    median, p = item.get("median") or 0.0, item.get("p_covered") or 0.0
    if median <= 0 or p <= reject_below:
        return 0.0
    return float(median * np.exp(-spread * norm.ppf(reject_below / p)))


def main() -> None:
    rows = load()
    actual = sum(cost(i.get("b") or 0.0, inc) for i, inc in rows)

    best = (0.0, 0.0, float("inf"))
    for rb in np.linspace(0.30, 0.95, 27):
        for sp in np.linspace(0.3, 1.6, 27):
            c = sum(cost(limit(i, rb, sp), inc) for i, inc in rows)
            if c < best[2]:
                best = (rb, sp, c)

    oracle = 0.0
    for _item, inc in rows:
        candidates = [0.0] + sorted(a for a, _ in inc) + [float("inf")]
        oracle += min(cost(c, inc) for c in candidates)

    n = sum(len(inc) for _, inc in rows)
    print(f"{len(rows)} items, {n} incoming charges with a visible charge price\n")
    print(f"actual b                          {actual:>10.0f}")
    print(
        f"tuned rule  REJECT_BELOW={best[0]:.2f} spread={best[1]:.2f}  {best[2]:>10.0f}"
        f"   saves {actual - best[2]:+.0f}"
    )
    print(f"oracle per-item b                 {oracle:>10.0f}   saves {actual - oracle:+.0f}")
    head = actual - oracle
    print(
        f"\nheadroom {head:.0f} ({head / actual * 100:.1f}% of reviewer cost); "
        f"retuning the current rule shape captures {(actual - best[2]) / head * 100:.1f}% of it"
    )


if __name__ == "__main__":
    main()
