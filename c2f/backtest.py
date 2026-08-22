"""Settle a pricing policy against the games that have already been played.

For every reviewed item we know what the field charged, what it paid and what it rejected, so a
candidate `a` and `b` can be scored against the real opposition instead of a simulated one:

  income   n * a * [P(a <= t) + (1 - P(a <= t)) * r(a)]
  cost     per incoming charge x: x when x <= b, 1.5x when x > b and x was fair, else 0

`P(a <= t)` comes from the bracket the field proved, log-linear between the bounds. `r(a)` is
the share of reviewers that pays a fraud charge of that size, fitted on the other games by
`c2f/accept.py` (the same model `c2f/bench.py` settles with, so the two cannot disagree): a
charge above `t` is not worthless, about a quarter of the field pays one at the price level,
and scoring it 0 makes a sweep prefer arbitrarily large charges.

Two rules keep the numbers honest, both learned by getting them wrong:
  - bounds come from the other teams only, so a policy cannot move its own yardstick;
  - an item nobody ever charged above is closed at `t_hi = t_lo * 1.61`, the measured ratio,
    rather than left open and credited half the income at any charge (decision 23).

  uv run python -m c2f.backtest                 the shipped policy against what we submitted
  uv run python -m c2f.backtest --games 8 10    restrict to some games
"""

import argparse
import json
import math
from dataclasses import dataclass

from c2f import accept, calibrate, pricing
from c2f.models import Estimate, LineItem, Submission

# Ratio between the two bounds on the items where both are known, geometric mean over the
# reviewed games. Closes the bracket on items nobody ever charged above.
HI_RATIO = 1.61


@dataclass
class Item:
    """One reviewed line item: what we believed, what the field proved, what it sent us."""

    game: int
    position: int
    opponents: int
    description: str
    unit: str  # the calibration keys its finest shifts on trade x unit, so replay needs it
    quantity: float
    estimate: Estimate | None  # None when the pipeline produced nothing for this item
    t_lo: float
    t_hi: float | None
    incoming: list[tuple[float, str]]  # (charge, "fair" | "fraud") from every other team
    submitted: tuple[float, float]  # what we actually sent, for the replay baseline

    @property
    def bracket(self) -> tuple[float, float]:
        if self.t_lo <= 0:
            return 0.0, 0.0  # nobody was ever paid for it: treat as uncovered, t = 0
        return self.t_lo, self.t_hi or self.t_lo * HI_RATIO


def load(games: list[int] | None = None) -> list[Item]:
    rows: list[Item] = []
    for line in accept.games_path().read_text().splitlines():
        game = json.loads(line)
        if games and game["game_id"] not in games:
            continue
        us = game["team"]
        for it in game["items"]:
            lo, hi = 0.0, math.inf
            for team, record in game["teams"].items():
                other = record["items"].get(str(it["position"]))
                if team == us or not other or not other["a"]:
                    continue
                if other["verdict"] == "fair":
                    lo = max(lo, other["a"])
                elif other["verdict"] == "fraud":
                    hi = min(hi, other["a"])
            estimate = None
            if it.get("median") is not None and it.get("p_covered") is not None:
                estimate = Estimate(
                    position=it["position"],
                    p_covered=it["p_covered"],
                    median=it["median"],
                    sigma=it.get("sigma") or calibrate.DEFAULT_SPREAD,
                    stated_value=it["stated_value"],
                    kind=it.get("kind") or "service",
                    # the trade was not always logged; recover it the way the live path does
                    trade=calibrate.infer_trade(it.get("description", ""), it.get("trade", "")),
                )
            rows.append(
                Item(
                    game=game["game_id"],
                    position=it["position"],
                    opponents=game["n_opp"],
                    description=it["description"],
                    unit=it.get("unit") or "",
                    quantity=it.get("quantity") or 1.0,
                    estimate=estimate,
                    t_lo=lo,
                    t_hi=None if hi == math.inf else hi,
                    incoming=[
                        (x["a"] or 0.0, x["verdict"]) for x in it["incoming"] if (x["a"] or 0) > 0
                    ],
                    submitted=(it["a"] or 0.0, it["b"] or 0.0),
                )
            )
    return rows


def p_fair(charge: float, item: Item) -> float:
    lo, hi = item.bracket
    if charge <= 0:
        return 1.0
    if lo <= 0:
        return 0.0
    if charge <= lo:
        return 1.0
    if charge >= hi:
        return 0.0
    return 1.0 - math.log(charge / lo) / math.log(hi / lo)


def income(charge: float, item: Item, field: accept.Field) -> float:
    if charge <= 0:
        return 0.0
    fair = p_fair(charge, item)
    anchor = item.bracket[0] or (item.estimate.median if item.estimate else 0.0)
    return item.opponents * charge * (fair + (1 - fair) * field.rate(charge, anchor))


def cost(limit: float, item: Item) -> float:
    total = 0.0
    for charge, verdict in item.incoming:
        if charge <= limit:
            total += charge
        elif verdict == "fair":
            total += 1.5 * charge
    return total


def shipped(
    items: list[Item],
    cal: calibrate.Calibration,
    charge_policy: pricing.ChargePolicy | None = None,
) -> dict[int, Submission]:
    """What `c2f.pricing.decide` submits for one game, given calibrated estimates.

    Priced per game, because `decide` looks at the whole case to spot an uninsured one.
    """
    priced = [
        cal.apply(
            i.estimate,
            LineItem(
                position=i.position,
                description=i.description,
                quantity=i.quantity,
                unit=i.unit,
            ),
        )
        for i in items
        if i.estimate
    ]
    by_position = {
        s.position: s for s in pricing.decide(priced, cal.spread, charge_policy=charge_policy)
    }
    return by_position


def evaluate(
    rows: list[Item],
    policy=None,
    *,
    before_only: bool = False,
    charge_policy: pricing.ChargePolicy | None = None,
) -> dict:
    """Net money of a policy using leave-one-out or genuinely historical fits.

    `policy` maps (Item, Calibration) to (a, b). None means the shipped `pricing.decide`.
    `before_only=True` is the production-shaped check: game N sees only games below N.
    """
    income_total = cost_total = 0.0
    per_game: dict[int, float] = {}
    for game in sorted({r.game for r in rows}):
        cal = (
            calibrate.calibration(before_game=game)
            if before_only
            else calibrate.calibration(exclude_game=game)
        )
        field = accept.fit(before_game=game) if before_only else accept.fit(exclude_game=game)
        here = [r for r in rows if r.game == game]
        default = shipped(here, cal, charge_policy) if policy is None else {}
        for item in here:
            if policy is not None:
                a, b = policy(item, cal)
            else:
                sub = default.get(item.position)
                a, b = (sub.charge, sub.limit) if sub else (0.0, 0.0)
            got, paid = income(a, item, field), cost(b, item)
            income_total += got
            cost_total += paid
            per_game[game] = per_game.get(game, 0.0) + got - paid
    return {
        "income": income_total,
        "cost": cost_total,
        "net": income_total - cost_total,
        "per_game": per_game,
    }


def tune_charge_policy(
    rows: list[Item],
    candidates: list[pricing.ChargePolicy],
    *,
    minimum_gain: float = 5000.0,
) -> tuple[pricing.ChargePolicy, dict]:
    """Choose a charge config on a production-shaped backtest, with a materiality guard."""
    baseline = pricing.DEFAULT_CHARGE_POLICY
    baseline_result = evaluate(rows, before_only=True, charge_policy=baseline)
    scored = [(evaluate(rows, before_only=True, charge_policy=p), p) for p in candidates]
    best_result, best_policy = max(scored, key=lambda pair: pair[0]["net"])
    gain = best_result["net"] - baseline_result["net"]
    if gain < minimum_gain:
        return baseline, {"gain": gain, "result": baseline_result}
    return best_policy, {"gain": gain, "result": best_result}


def replay(rows: list[Item]) -> dict:
    """What the numbers we actually sent earned, settled the same way."""
    field = accept.fit()
    got = sum(income(r.submitted[0], r, field) for r in rows)
    paid = sum(cost(r.submitted[1], r) for r in rows)
    return {"income": got, "cost": paid, "net": got - paid}


def report(label: str, result: dict, base: dict | None = None) -> None:
    delta = f"{result['net'] - base['net']:>+11.0f}" if base else " " * 11
    print(
        f"{label:<40}{result['income']:>11.0f}{result['cost']:>11.0f}{result['net']:>11.0f}{delta}"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--games", type=int, nargs="*")
    parser.add_argument("--tune-charges", action="store_true")
    args = parser.parse_args()
    rows = load(args.games)
    field = accept.fit()
    print(f"{len(rows)} items over {len({r.game for r in rows})} games, log {accept.games_path()}")
    print(f"calibration {calibrate.calibration().as_dict()}")
    print(f"field       {field.as_dict()}\n")
    print(f"{'policy':<40}{'income':>11}{'cost':>11}{'net':>11}{'vs live':>11}")
    base = replay(rows)
    report("replay of what we submitted", base)
    report("submit nothing", evaluate(rows, lambda i, c: (0.0, 0.0)), base)
    oracle = {
        "income": sum(income(r.t_lo, r, field) for r in rows),
        "cost": sum(cost(r.t_lo, r) for r in rows),
    }
    oracle["net"] = oracle["income"] - oracle["cost"]
    report("oracle: a = b = t_lo", oracle, base)
    report("shipped policy (leave one game out)", evaluate(rows), base)
    report("shipped policy (past games only)", evaluate(rows, before_only=True), base)
    if args.tune_charges:
        candidates = [
            pricing.ChargePolicy(uncovered_multiplier=u, covered_multiplier=c)
            for u in (0.45, 0.55, 0.65, 0.75, 0.85, 1.0, 1.25, 1.5)
            for c in (0.75, 0.8, 0.85, 0.9, 0.95, 1.0, 1.05, 1.1)
        ]
        recommended, evidence = tune_charge_policy(rows, candidates)
        print(f"\nrecommended charge policy {recommended} ({evidence['gain']:+.0f} vs default)")


if __name__ == "__main__":
    main()
