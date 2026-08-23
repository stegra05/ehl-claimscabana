"""Sweep candidate price-selection rules for settled money and for estimator slope.

The charge rule is a fixed multiple of one number, the aggregated median, so every question
about "which price do we send" is a question about how the four voice medians collapse into
that one number. This sweep settles candidates the same way `c2f.backtest` settles the shipped
policy (walk-forward, brackets from the other teams only, `r(a)` fitted on the other games) and
prints, next to the money, the statistic the money does not show: the slope of log a on log t.

A slope below 1 means the charge is shrunk towards a typical price: too high on cheap lines and
too low on expensive ones. Read it with two caveats. It is computed on the items with a proven
t_lo, which is 184 of 312 over games 54 to 82, while all of them count in the money column; and
on the expensive end most of those have no upper bound, so their t_mid is a constant times a
lower bound and the true shrinkage there is worse than the number says. The slope is also not a
proxy for money: the power candidates below reach 0.87 to 1.05 and lose heavily.

Every candidate is expressed as a MULTIPLIER on the stored median, never as a recomputation of
it. Games 30 to 53 stored the calibration-shifted median rather than the raw aggregate, so a
candidate that rebuilds the median from `out/runs.jsonl` moves the baseline as well as the rule
and the delta stops meaning anything. With a multiplier, an item the rule does not touch is
byte-identical to what the shipped policy submits.

  uv run python -m c2f.price_sweep                  every candidate, every window
  uv run python -m c2f.price_sweep --windows 54-78
"""

import argparse
import json
import math
import statistics
from collections import defaultdict

from c2f import backtest, pricing
from c2f.models import LineItem
from c2f.paths import runs_path

# Bracket closure used by c2f.backtest for an item nobody charged above; the geometric middle of
# [t_lo, 1.61 t_lo] is 1.27 t_lo.
OPEN_BRACKET_MID = 1.27
# Pivot for the power transform: the median stays put here and only the tails move. 300 EUR is
# the middle of the reviewed items by count.
PIVOT = 300.0


def voices() -> dict[tuple[int, int], list[float]]:
    """Raw per-voice medians by (game, position), from the assessment log."""
    out: dict[tuple[int, int], list[float]] = {}
    path = runs_path()
    if not path.exists():
        return out
    for line in path.read_text().splitlines():
        record = json.loads(line)
        game = record.get("game_id")
        if not game or not record.get("assessment_raw"):
            continue
        seen: dict[int, list[float]] = defaultdict(list)
        for block in record["assessment_raw"]:
            if not isinstance(block, dict) or "items" not in block:
                continue  # runs before game 20 logged a bare item list with no model label
            for item in block["items"]:
                price = item.get("price_median")
                if price and price > 0:
                    seen[item["position"]].append(price)
        for position, prices in seen.items():
            out[(game, position)] = prices
    return out


def log_median(prices: list[float]) -> float:
    return math.exp(statistics.median(math.log(p) for p in prices)) if prices else 0.0


def geometric(prices: list[float]) -> float:
    return math.exp(sum(math.log(p) for p in prices) / len(prices)) if prices else 0.0


def escalation(threshold: float, keep: int = 2):
    """Lift the estimate onto the highest voices when the voices disagree by `threshold`.

    Three of the four voices are Gemini calls that share a prompt and a price table, so the
    median of four is the geometric mean of the two middle Gemini values and the blind Luna
    call can only ever pull the estimate down. Where the voices are within a factor of each
    other that costs nothing; where they are far apart it discards the only independent
    opinion, and on the expensive lines that opinion is the one the expert agrees with.
    """

    def factor(prices: list[float]) -> float:
        if len(prices) < 2:
            return 1.0
        base = log_median(prices)
        if base <= 0 or max(prices) / min(prices) < threshold:
            return 1.0
        return geometric(sorted(prices)[-keep:]) / base

    return factor


def power(gamma: float, pivot: float = PIVOT, one_sided: bool = False):
    """Undo the shrinkage: multiply by (median / pivot) ** gamma.

    A shrunk estimator has log m = alpha + beta log t with beta < 1. Raising the estimate by a
    power of its own size raises the slope to beta (1 + gamma) without touching the pivot, so
    the rule is a rotation about a typical line rather than a level change. Level changes are
    already known to lose at every multiple (docs/reports/g043-charge-level-audit.md).

    `one_sided` keeps the lower half alone. A fair charge is paid in full whichever way the
    reviewer votes, so cutting a small charge gives up certain income to buy accuracy nobody
    pays for.
    """

    def factor_from_median(median: float) -> float:
        if median <= 0:
            return 1.0
        f = (median / pivot) ** gamma
        return max(f, 1.0) if one_sided else f

    return factor_from_median


def combine(*factors):
    def f(prices: list[float], median: float, estimate=None) -> float:
        out = 1.0
        for fn in factors:
            out *= fn(prices) if fn.__code__.co_varnames[0] == "prices" else fn(median)
        return out

    return f


def slope(pairs: list[tuple[float, float]]) -> tuple[float, float, int]:
    """OLS of log a on log t_mid: (slope, residual sd, n)."""
    pairs = [(t, a) for t, a in pairs if t > 0 and a > 0]
    if len(pairs) < 3:
        return float("nan"), float("nan"), len(pairs)
    xs = [math.log(t) for t, _ in pairs]
    ys = [math.log(a) for _, a in pairs]
    mx, my = statistics.mean(xs), statistics.mean(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True))
    b = sxy / sxx
    a0 = my - b * mx
    residuals = [y - (a0 + b * x) for x, y in zip(xs, ys, strict=True)]
    return b, statistics.pstdev(residuals), len(pairs)


def t_mid(item: backtest.Item) -> float:
    if item.t_lo <= 0:
        return 0.0
    return math.sqrt(item.t_lo * item.t_hi) if item.t_hi else OPEN_BRACKET_MID * item.t_lo


def run(rows: list[backtest.Item], adjust, raw: dict) -> tuple[dict, tuple[float, float, int]]:
    """Settle one candidate and measure the slope of the charges it would have sent."""
    charges: dict[tuple[int, int], float] = {}
    cache: dict[int, dict[int, tuple[float, float]]] = {}

    def policy(item: backtest.Item, cal):
        if item.game not in cache:
            here = [r for r in rows if r.game == item.game and r.estimate]
            priced = []
            for i in here:
                estimate = i.estimate
                f = adjust(raw.get((i.game, i.position), []), estimate.median, estimate)
                if f != 1.0:
                    estimate = estimate.model_copy(update={"median": round(estimate.median * f, 2)})
                priced.append(
                    cal.apply(
                        estimate,
                        LineItem(
                            position=i.position,
                            description=i.description,
                            quantity=i.quantity,
                            unit=i.unit,
                        ),
                    )
                )
            cache[item.game] = {
                s.position: (s.charge, s.limit) for s in pricing.decide(priced, cal.spread)
            }
        a, b = cache[item.game].get(item.position, (0.0, 0.0))
        charges[(item.game, item.position)] = a
        return a, b

    result = backtest.evaluate(rows, policy)
    pairs = [(t_mid(r), charges.get((r.game, r.position), 0.0)) for r in rows]
    return result, slope(pairs)


def candidates() -> list[tuple[str, object]]:
    keep = lambda prices: 1.0  # noqa: E731 - the shipped rule changes nothing
    return [
        ("shipped", combine(keep)),
        ("escalate >2.0x -> top2", combine(escalation(2.0))),
        ("escalate >2.5x -> top2", combine(escalation(2.5))),
        ("escalate >3.0x -> top2", combine(escalation(3.0))),
        ("escalate >4.0x -> top2", combine(escalation(4.0))),
        ("power 0.10 two-sided", combine(power(0.10))),
        ("power 0.20 two-sided", combine(power(0.20))),
        ("power 0.30 two-sided", combine(power(0.30))),
        ("power 0.10 one-sided", combine(power(0.10, one_sided=True))),
        ("power 0.20 one-sided", combine(power(0.20, one_sided=True))),
        ("power 0.30 one-sided", combine(power(0.30, one_sided=True))),
        ("esc 2.5x + power 0.10 1s", combine(escalation(2.5), power(0.10, one_sided=True))),
        ("esc 2.5x + power 0.20 1s", combine(escalation(2.5), power(0.20, one_sided=True))),
        ("esc 2.5x + power 0.30 1s", combine(escalation(2.5), power(0.30, one_sided=True))),
        ("esc 3.0x + power 0.20 1s", combine(escalation(3.0), power(0.20, one_sided=True))),
        ("esc 3.0x + power 0.20 2s", combine(escalation(3.0), power(0.20))),
        ("SHIPPED c2f.assess", shipped_rule()),
    ]


def shipped_rule():
    """What `c2f.assess.point_estimate` does now, as a multiplier this harness can settle.

    Keeping it in the candidate list is the regression guard: if the two ever disagree, one of
    them has drifted from the rule the numbers in `point_estimate` were measured on.
    """
    from c2f import assess

    def f(prices: list[float], median: float, estimate=None) -> float:
        if len(prices) < 2:
            return 1.0
        p_covered = estimate.p_covered if estimate is not None else 1.0
        return assess.point_estimate(prices, p_covered) / log_median(prices)

    return f


WINDOWS = {
    "20-39": range(20, 40),
    "40-53": range(40, 54),
    "54-65": range(54, 66),
    "66-78": range(66, 79),
    "54-78": range(54, 79),
    "54-82": range(54, 83),
    "54-97": range(54, 98),
}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--windows", nargs="*", default=list(WINDOWS))
    args = parser.parse_args()
    raw = voices()
    loaded = {
        name: [r for r in backtest.load(list(WINDOWS[name])) if r.estimate] for name in args.windows
    }
    header = "".join(f"{name:>22}" for name in args.windows)
    print(f"{'rule':<28}{header}")
    print(f"{'':<28}" + "".join(f"{'net':>11}{'slope':>11}" for _ in args.windows))
    base: dict[str, float] = {}
    for label, adjust in candidates():
        cells = ""
        for name in args.windows:
            result, (b, _sd, _n) = run(loaded[name], adjust, raw)
            if label == "shipped":
                base[name] = result["net"]
                cells += f"{result['net']:>11,.0f}{b:>11.2f}"
            else:
                cells += f"{result['net'] - base[name]:>+11,.0f}{b:>11.2f}"
        print(f"{label:<28}{cells}")


if __name__ == "__main__":
    main()
