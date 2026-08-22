"""Post-game digest: where our money went, and what our acceptance limit cost us.

OFF THE CASE CLOCK ONLY. cost_digest refetches every completed game (paginated network work,
one round trip per page) and limit_digest sweeps a grid over every reviewed item. Neither may
run between a case release and a submission. c2f/run.py calls both from the same gap that
already runs the reviews, gated on more than 90 seconds remaining and handed a deadline that
leaves the case pipeline its full window: both stop early rather than overrun it.

cost_digest splits each side into the two things that get conflated:

  accepted   we said yes and paid the charge.
  penalty    we said no and still had to pay, because the charge was fair. `amount` on such
             a row is the CHARGE a, not the settlement, so the cost is 1.5a and the 0.5a
             excess is the avoidable part. Verified against every row whose issuer charge is
             recoverable from the reviewed game log.

The issuer side is the mirror image and is valued the same way: a fair charge of ours that a
reviewer rejected pays us 1.5a, not a, so `income` must apply the same multiplier the cost
side does or `net` compares an event against itself at two different prices.

limit_digest replays every incoming charge against a candidate b. Each charge is known fair
or fraud (c2f/review.py recovered the verdict), so the insurer cost of any limit is exact:
a <= b accepts and pays a; a > b pays 1.5a if the charge was fair and 0 if it was fraud. Its
cost model reproduces review.py's own penalty_cost and wrong_accept_cost totals. It replays
c2f/pricing.limit itself rather than a copy, with REJECT_BELOW and the spread cap opened up
as sweep knobs, so the valuables branch, the stated-value branch order and the own-charge
clamp are the ones production actually ran.

Four reference points are printed and the gaps between them are the point: the b we
submitted, the same rule replayed at today's knobs, the best retuning of those knobs, and the
best possible per-item b chosen with hindsight, which no rule reaches but which bounds what
any b rule could achieve.

Savings are measured against the replay, never against the b we submitted. Those two differ
on most historical items and the difference is model error, not headroom: the recorded b came
from a per-game calibrated spread that nothing persisted, under a rule that has changed since
(SPREAD_CAP and the valuables branch both postdate the early games). The digest prints that
gap on its own line so it stays visible instead of inflating a tuning result.

Fraud charges nobody paid carry amount 0, so their `a` is invisible in team-scoped rows and
they are excluded from the replay. That biases it IN FAVOUR of a loose b, so a loose b
losing is a real result rather than an artefact.

  uv run python -m c2f.scoreboard
"""

import json
import time
from pathlib import Path

import numpy as np

from c2f import api, eval_client, pricing, ui
from c2f.models import Estimate

DATA = Path(__file__).resolve().parent.parent / "data"


def _games_path() -> Path:
    """Resolved per call, not at import: c2f/run.py holds this module for a whole session and
    review_finished() creates out/games.jsonl partway through it."""
    live = Path("out/games.jsonl")
    return live if live.exists() else DATA / "games.jsonl"


def _out_of_time(deadline: float | None) -> bool:
    return deadline is not None and time.monotonic() >= deadline


def cost_digest(deadline: float | None = None) -> None:
    """Per-game income, accepted cost and wrongful-reject penalty, from the live endpoint."""
    ui.rule("WHERE THE MONEY WENT", ui.BOLD)
    header = f"{'game':>4} {'items':>5} | {'income':>9} {'accepted':>9} {'penalty':>9} {'net':>9}"
    print(ui.paint(header, ui.DIM))
    totals = {"income": 0.0, "accepted": 0.0, "penalty": 0.0, "wrong": 0}
    games = [g for g in api.leaderboard_games() if g["status"] == "completed"]
    for n, game in enumerate(games):
        if _out_of_time(deadline):
            ui.note(f"out of time: {len(games) - n} of {len(games)} games not fetched", ui.YELLOW)
            break
        rows = eval_client.fetch_transactions(game["id"])
        issued = [r for r in rows if r["issuer"] == eval_client.TEAM]
        reviewed = [r for r in rows if r["reviewer"] == eval_client.TEAM]
        # Both sides value a rejected-but-paid row at 1.5a: we owe it as reviewer, we are owed
        # it as issuer. amount is a on such a row, never the settlement.
        income = sum(r["amount"] for r in issued if r["accepted"]) + 1.5 * sum(
            r["amount"] for r in issued if not r["accepted"] and r["amount"] > 0
        )
        accepted = sum(r["amount"] for r in reviewed if r["accepted"])
        penalised = [r for r in reviewed if not r["accepted"] and r["amount"] > 0]
        penalty = 1.5 * sum(r["amount"] for r in penalised)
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
    out = {
        "income": f"{totals['income']:,.0f}",
        "cost": f"{cost:,.0f}",
        "net": f"{totals['income'] - cost:,.0f}",
    }
    if cost:
        out["penalty share"] = (
            f"{totals['penalty'] / cost * 100:.1f}% over {totals['wrong']} charges"
        )
        out["avoidable (0.5a excess)"] = f"{totals['penalty'] / 3:,.0f}"
    ui.kv(out)


def _reviewed() -> list[tuple[dict, list[tuple[float, bool]]]]:
    games = _games_path()
    if not games.exists():
        return []
    out = []
    for line in games.read_text().splitlines():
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
    """c2f.pricing.limit itself, with both knobs opened up.

    Rebuilds the Estimate the item was priced from so every branch of the production rule
    applies: the valuables multiplier, the stated-value ordering, and the clamp to our own
    charge that pricing.decide always passes. spread_cap is lifted to infinity because
    SPREAD_CAP would otherwise silently pin the swept spread at 0.22.
    """
    est = Estimate(
        position=item.get("position") or 0,
        p_covered=item.get("p_covered") or 0.0,
        median=item.get("median") or 0.0,
        sigma=item.get("sigma") or 0.0,
        stated_value=item.get("stated_value"),
        kind=item.get("kind") or "service",
        trade=item.get("trade") or "",
    )
    return pricing.limit(
        est,
        spread=spread,
        own_charge=item.get("a"),
        reject_below=reject_below,
        spread_cap=float("inf"),
    )


def limit_digest(deadline: float | None = None) -> None:
    """What our b cost, what the same rule costs today, what retuning it costs, and what a
    perfect per-item b would cost."""
    rows = _reviewed()
    if not rows:
        ui.note("no reviewed games yet: run c2f.review first", ui.YELLOW)
        return
    ui.rule("WHAT OUR ACCEPTANCE LIMIT COST", ui.BOLD)
    actual = sum(_cost(item.get("b") or 0.0, inc) for item, inc in rows)
    current = sum(
        _cost(_limit(i, pricing.REJECT_BELOW, pricing.DEFAULT_SPREAD), inc) for i, inc in rows
    )
    oracle = 0.0
    for _item, inc in rows:
        # Cost is piecewise constant in b with breaks at each incoming a, so the breakpoints
        # plus the two open ends are an exhaustive candidate set.
        candidates = [0.0] + sorted(a for a, _ in inc) + [float("inf")]
        oracle += min(_cost(c, inc) for c in candidates)
    out = {
        "items / incoming charges": f"{len(rows)} / {sum(len(i) for _, i in rows)}",
        "our actual b (as submitted)": f"{actual:,.0f}",
        "rule at today's knobs": f"{current:,.0f}  "
        f"(model error vs submitted {current - actual:+,.0f})",
    }
    best: tuple[float, float, float] | None = None
    if _out_of_time(deadline):
        out["best retuning"] = "skipped: out of time"
    else:
        # The spread range must contain DEFAULT_SPREAD (0.22) or the sweep cannot express the
        # configuration it is being compared against.
        for reject_below in np.linspace(0.30, 0.95, 27):
            for spread in np.linspace(0.10, 1.60, 31):
                total = sum(_cost(_limit(i, reject_below, spread), inc) for i, inc in rows)
                if best is None or total < best[2]:
                    best = (reject_below, spread, total)
        assert best is not None  # the grid is never empty
        out["best retuning"] = (
            f"{best[2]:,.0f} at REJECT_BELOW={best[0]:.2f} spread={best[1]:.2f}"
            f"  (saves {current - best[2]:+,.0f})"
        )
    headroom = current - oracle
    out["perfect per-item b"] = f"{oracle:,.0f}  (saves {headroom:+,.0f})"
    if headroom and best is not None:
        out["retuning captures"] = f"{(current - best[2]) / headroom * 100:.1f}% of the headroom"
    ui.kv(out)


def main(deadline: float | None = None) -> None:
    """Both digests. `deadline` is a time.monotonic() value past which they stop early."""
    cost_digest(deadline)
    limit_digest(deadline)


if __name__ == "__main__":
    main()
