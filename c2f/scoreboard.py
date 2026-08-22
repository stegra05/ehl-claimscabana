"""Post-game digest: where our money went, and what our acceptance limit cost us.

OFF THE CASE CLOCK ONLY. cost_digest refetches every completed game (unbounded paginated
network work) and limit_digest sweeps a 27x27 grid over every reviewed item. Neither may run
between a case release and a submission. c2f/run.py calls both from the same gap that
already runs the reviews, gated on more than two minutes remaining.

cost_digest splits reviewer-side cost into the two things that get conflated:

  accepted   we said yes and paid the charge.
  penalty    we said no and still had to pay, because the charge was fair. `amount` on such
             a row is the CHARGE a, not the settlement, so the cost is 1.5a and the 0.5a
             excess is the avoidable part. Verified against every row whose issuer charge is
             recoverable from the reviewed game log.

limit_digest replays every incoming charge against a candidate b. Each charge is known fair
or fraud (c2f/review.py recovered the verdict), so the insurer cost of any limit is exact:
a <= b accepts and pays a; a > b pays 1.5a if the charge was fair and 0 if it was fraud. Its
cost model reproduces review.py's own penalty_cost and wrong_accept_cost totals. Three
reference points are printed and the gap between them is the point: the b we submitted, the
best retuning of c2f/pricing.limit's two knobs, and the best possible per-item b chosen with
hindsight, which no rule reaches but which bounds what any b rule could achieve.

Fraud charges nobody paid carry amount 0, so their `a` is invisible in team-scoped rows and
they are excluded from the replay. That biases it IN FAVOUR of a loose b, so a loose b
losing is a real result rather than an artefact.

  uv run python -m c2f.scoreboard
"""

import json
from pathlib import Path

import numpy as np
from scipy.stats import norm

from c2f import api, eval_client, ui

DATA = Path(__file__).resolve().parent.parent / "data"
GAMES = Path("out/games.jsonl") if Path("out/games.jsonl").exists() else DATA / "games.jsonl"


def cost_digest() -> None:
    """Per-game income, accepted cost and wrongful-reject penalty, from the live endpoint."""
    ui.rule("WHERE THE MONEY WENT", ui.BOLD)
    header = f"{'game':>4} {'items':>5} | {'income':>9} {'accepted':>9} {'penalty':>9} {'net':>9}"
    print(ui.paint(header, ui.DIM))
    totals = {"income": 0.0, "accepted": 0.0, "penalty": 0.0, "wrong": 0}
    for game in api.leaderboard_games():
        if game["status"] != "completed":
            continue
        rows = eval_client.fetch_transactions(game["id"])
        issued = [r for r in rows if r["issuer"] == eval_client.TEAM]
        reviewed = [r for r in rows if r["reviewer"] == eval_client.TEAM]
        income = sum(r["amount"] for r in issued)
        accepted = sum(r["amount"] for r in reviewed if r["accepted"])
        penalised = [r for r in reviewed if not r["accepted"] and r["amount"] > 0]
        penalty = 1.5 * sum(r["amount"] for r in penalised)  # amount is a; we owe 1.5a
        net = income - accepted - penalty
        totals["income"] += income
        totals["accepted"] += accepted
        totals["penalty"] += penalty
        totals["wrong"] += len(penalised)
        line = (
            f"{game['id']:>4} {len({r['line_item_index'] for r in rows}):>5} | "
            f"{income:>9,.0f} {accepted:>9,.0f} {penalty:>9,.0f} {net:>9,.0f}"
        )
        print(ui.paint(line, ui.RED if net < 0 else ""))
    cost = totals["accepted"] + totals["penalty"]
    if not cost:
        return
    ui.kv(
        {
            "income": f"{totals['income']:,.0f}",
            "cost": f"{cost:,.0f}",
            "net": f"{totals['income'] - cost:,.0f}",
            "penalty share": f"{totals['penalty'] / cost * 100:.1f}% "
            f"over {totals['wrong']} charges",
            "avoidable (0.5a excess)": f"{totals['penalty'] / 3:,.0f}",
        }
    )


def _reviewed() -> list[tuple[dict, list[tuple[float, bool]]]]:
    if not GAMES.exists():
        return []
    out = []
    for line in GAMES.read_text().splitlines():
        for item in json.loads(line)["items"]:
            inc = [
                (x["a"], x["verdict"] == "fair") for x in item["incoming"] if x.get("a") is not None
            ]
            if inc:
                out.append((item, inc))
    return out


def _cost(b: float, inc: list[tuple[float, bool]]) -> float:
    return sum(a if a <= b else (1.5 * a if fair else 0.0) for a, fair in inc)


def _limit(item: dict, reject_below: float, spread: float) -> float:
    """c2f.pricing.limit with both knobs exposed."""
    if item.get("stated_value"):
        return item["stated_value"] * 1.01
    median, p = item.get("median") or 0.0, item.get("p_covered") or 0.0
    if median <= 0 or p <= reject_below:
        return 0.0
    return float(median * np.exp(-spread * norm.ppf(reject_below / p)))


def limit_digest() -> None:
    """What our b cost, what retuning the rule would cost, and what a perfect b would cost."""
    rows = _reviewed()
    if not rows:
        ui.note("no reviewed games yet: run c2f.review first", ui.YELLOW)
        return
    ui.rule("WHAT OUR ACCEPTANCE LIMIT COST", ui.BOLD)
    actual = sum(_cost(item.get("b") or 0.0, inc) for item, inc in rows)
    best = (0.0, 0.0, float("inf"))
    for reject_below in np.linspace(0.30, 0.95, 27):
        for spread in np.linspace(0.3, 1.6, 27):
            total = sum(_cost(_limit(i, reject_below, spread), inc) for i, inc in rows)
            if total < best[2]:
                best = (reject_below, spread, total)
    oracle = 0.0
    for _item, inc in rows:
        candidates = [0.0] + sorted(a for a, _ in inc) + [float("inf")]
        oracle += min(_cost(c, inc) for c in candidates)
    headroom = actual - oracle
    ui.kv(
        {
            "items / incoming charges": f"{len(rows)} / {sum(len(i) for _, i in rows)}",
            "our actual b": f"{actual:,.0f}",
            "best retuning": f"{best[2]:,.0f} at REJECT_BELOW={best[0]:.2f} spread={best[1]:.2f}"
            f"  (saves {actual - best[2]:+,.0f})",
            "perfect per-item b": f"{oracle:,.0f}  (saves {headroom:+,.0f})",
            "retuning captures": f"{(actual - best[2]) / headroom * 100:.1f}% of the headroom"
            if headroom
            else "n/a",
        }
    )


def main() -> None:
    cost_digest()
    limit_digest()


if __name__ == "__main__":
    main()
