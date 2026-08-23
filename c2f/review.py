"""Evaluate a finished game from the public leaderboard.

t is never exposed, but transactions show the amount that actually flowed. A charge that was
rejected and still paid (amount > 0) was fair: t >= a. A charge that was rejected and not
paid was fraud: t < a. Since teams with b = 0 reject everything, every nonzero charge has a
rejected row, so every charge gets a verdict. Transaction rows expose the capped payment,
which can be below a for accepted fraud. Our exact charge comes from our own run log.

  uv run python -m c2f.review <game_id>      evaluate one game, append to out/games.jsonl
  uv run python -m c2f.review                 evaluate every completed game not yet logged
"""

import json
import math
import os
import sys
from collections import defaultdict
from datetime import UTC, datetime

from c2f import api
from c2f.paths import DATA, GAMES_LOG, runs_path


def charges(rows: list[dict], team: str) -> dict[int, dict]:
    """Per item: inferred charge, capped payment, verdict, and acceptances."""
    by_item: dict[int, list[dict]] = defaultdict(list)
    for t in rows:
        if t["issuer"] == team:
            by_item[t["line_item_index"]].append(t)
    out = {}
    for p, txs in by_item.items():
        paid = max(t["amount"] for t in txs)
        rejected = [t for t in txs if not t["accepted"]]
        accepted = [t["reviewer"] for t in txs if t["accepted"]]
        if not rejected:
            verdict, a = "zero", 0.0
        elif any(t["amount"] > 0 for t in rejected):
            verdict, a = "fair", paid
        else:
            verdict, a = "fraud", paid or None
        out[p] = {
            "a": a,
            "paid": paid,
            "verdict": verdict,
            "accepted_by": sorted(accepted),
        }
    return out


def our_run(game_id: int) -> dict | None:
    runs = runs_path()
    if not runs.exists():
        return None
    rec = None
    for line in runs.read_text().splitlines():
        r = json.loads(line)
        if r.get("game_id") == game_id and "priced" in r:
            rec = r
    return rec


def review(game_id: int, team: str) -> dict:
    tx = api.transactions(game_id, team)
    reviewed = [t for t in tx if t["reviewer"] == team]
    n_opp = len({t["reviewer"] for t in tx if t["issuer"] == team})
    active = [team] + sorted(
        {t["issuer"] for t in reviewed if t["amount"] > 0 or not t["accepted"]}
    )
    run = our_run(game_id)
    sub = {s["position"]: s for s in run["submission"]} if run else {}
    teams: dict[str, dict] = {}
    lo: dict[int, float] = defaultdict(float)
    hi: dict[int, float] = defaultdict(lambda: math.inf)
    for name in active:
        rows = tx if name == team else api.transactions(game_id, name)
        items = charges(rows, name)
        if name == team:
            for p, it in items.items():
                # Transaction amounts are capped payouts, not necessarily our submitted
                # charge. Our run log is authoritative for our own a.
                if p in sub:
                    it["a"] = sub[p]["charge"]
        for p, it in items.items():
            if it["verdict"] == "fair":
                lo[p] = max(lo[p], it["a"])
            elif it["verdict"] == "fraud" and it["a"]:
                hi[p] = min(hi[p], it["a"])
        perf = api.performance(name, game_id)
        teams[name] = {
            "items": items,
            "income": perf["income"],
            "costs": perf["costs"],
            "net": perf["net"],
            "fair_total": round(sum(i["a"] for i in items.values() if i["verdict"] == "fair"), 2),
            "fraud_items": sorted(p for p, i in items.items() if i["verdict"] == "fraud"),
            "fraud_paid": round(
                sum(
                    i["paid"] * len(i["accepted_by"])
                    for i in items.values()
                    if i["verdict"] == "fraud"
                ),
                2,
            ),
        }
    # The submitted a/b were produced from the calibrated estimates. Persist those exact
    # inputs so later replay does not apply today's calibration to yesterday's raw output.
    est = {e["position"]: e for e in run["priced"]} if run else {}
    line = {i["position"]: i for i in run["items"]} if run else {}
    ours = teams[team]["items"]
    out_items = []
    for p in sorted({t["line_item_index"] for t in tx}):
        it = ours.get(p, {"a": 0.0, "paid": 0.0, "verdict": "zero", "accepted_by": []})
        incoming = []
        penalty = wrong = 0.0
        for name in active[1:]:
            o = teams[name]["items"].get(p)
            if not o or o["verdict"] == "zero":
                continue
            acc = team in o["accepted_by"]
            incoming.append({"team": name, "a": o["a"], "verdict": o["verdict"], "accepted": acc})
            if o["verdict"] == "fair" and not acc:
                penalty += 0.5 * o["a"]
            if o["verdict"] == "fraud" and acc:
                wrong += o["a"] or 0
        e = est.get(p, {})
        out_items.append(
            {
                "position": p,
                "description": line.get(p, {}).get("description", ""),
                "quantity": line.get(p, {}).get("quantity"),
                "unit": line.get(p, {}).get("unit", ""),
                "a": it["a"],
                "paid_per_acceptance": it["paid"],
                "b": sub[p]["limit"] if p in sub else None,
                "verdict": it["verdict"],
                "t_lo": lo.get(p, 0.0),
                "t_hi": None if hi[p] == math.inf else hi[p],
                "median": e.get("median"),
                "sigma": e.get("sigma"),
                "p_covered": e.get("p_covered"),
                "kind": e.get("kind"),
                "trade": e.get("trade", ""),
                "stated_value": e.get("stated_value"),
                "cap_kind": e.get("cap_kind", "none"),
                "cap": e.get("cap"),
                "comparable_median": e.get("comparable_median"),
                "comparable_supported_median": e.get("comparable_supported_median"),
                "comparable_count": e.get("comparable_count", 0),
                "comparable_eligible": e.get("comparable_eligible", False),
                "comparable_sources": e.get("comparable_sources", []),
                "incoming": incoming,
                "penalty_cost": round(penalty, 2),
                "wrong_accept_cost": round(wrong, 2),
            }
        )
    standings = api.standings(game_id)
    return {
        "time": datetime.now(UTC).isoformat(timespec="seconds"),
        "game_id": game_id,
        "assessment_version": run.get("assessment_version") if run else None,
        "team": team,
        "rank": next(s["rank"] for s in standings if s["team_name"] == team),
        "n_teams": len(standings),
        "n_opp": n_opp,
        "performance": teams[team] | {"items": None},
        "leader": standings[0],
        "teams": teams,
        "items": out_items,
    }


def print_review(r: dict) -> None:
    p = r["performance"]
    print(
        f"game {r['game_id']}: rank {r['rank']}/{r['n_teams']} net {p['net']:.0f} "
        f"(income {p['income']:.0f}, costs {p['costs']:.0f}); leader {r['leader']['team_name']} "
        f"net {r['leader']['net']:.0f}; {len(r['teams'])} teams charged anything"
    )
    print(
        f"{'team':<20} {'fair':>8} {'fraud paid':>10} {'income':>8} {'costs':>8} {'net':>8}"
        "  fraud items"
    )
    for name, t in sorted(r["teams"].items(), key=lambda kv: -kv[1]["net"]):
        print(
            f"{name:<20} {t['fair_total']:>8.0f} {t['fraud_paid']:>10.0f} {t['income']:>8.0f}"
            f" {t['costs']:>8.0f} {t['net']:>8.0f}  {t['fraud_items']}"
        )
    print(
        f"\n{'pos':>3} {'a':>8} {'b':>8} {'ours':<5} {'t_lo':>8} {'t_hi':>8} {'median':>8}"
        f" {'sig':>4} {'pcov':>4} {'pen':>5} {'wrong':>5}  description"
    )
    for it in r["items"]:
        a = f"{it['a']:8.2f}" if it["a"] is not None else f"{'?':>8}"
        hi = f"{it['t_hi']:8.2f}" if it["t_hi"] is not None else f"{'':>8}"
        med = f"{it['median']:8.0f}" if it["median"] is not None else f"{'':>8}"
        sig = f"{it['sigma']:4.2f}" if it["sigma"] is not None else "    "
        pc = f"{it['p_covered']:4.2f}" if it["p_covered"] is not None else "    "
        print(
            f"{it['position']:>3} {a} {it['b'] or 0:8.2f} {it['verdict']:<5} {it['t_lo']:8.2f} {hi}"
            f" {med} {sig} {pc} {it['penalty_cost']:5.0f} {it['wrong_accept_cost']:5.0f}"
            f"  {it['description'][:40]}"
        )
    ratios = [
        math.log(it["t_lo"] / it["median"]) for it in r["items"] if it["median"] and it["t_lo"] > 0
    ]
    if ratios:
        print(
            f"\nlog(t_lo / median) over {len(ratios)} items: mean {sum(ratios) / len(ratios):+.2f},"
            f" min {min(ratios):+.2f}, max {max(ratios):+.2f}  (lower bound on the true bias)"
        )
    uncovered = [it["position"] for it in r["items"] if it["t_hi"] is not None and it["t_lo"] == 0]
    print(
        f"our charges: fair {p['fair_total']:.0f}, fraud items {p['fraud_items']}; review losses:"
        f" penalties {sum(i['penalty_cost'] for i in r['items']):.0f},"
        f" wrong accepts {sum(i['wrong_accept_cost'] for i in r['items']):.0f};"
        f" items with fraud and no fair charge (t = 0 suspects): {uncovered}"
    )


def reviewed_games() -> set[int]:
    games = set()
    for p in (GAMES_LOG, DATA / "games.jsonl"):
        if p.exists():
            games.update(
                json.loads(line)["game_id"] for line in p.read_text().splitlines() if line.strip()
            )
    return games


def log_review(game_id: int, team: str) -> dict:
    r = review(game_id, team)
    GAMES_LOG.parent.mkdir(exist_ok=True)
    with GAMES_LOG.open("a") as f:
        f.write(json.dumps(r) + "\n")
    print_review(r)
    return r


def main() -> None:
    team = os.environ["C2F_TEAM"]
    if len(sys.argv) > 1:
        log_review(int(sys.argv[1]), team)
        return
    done = reviewed_games()
    for g in api.leaderboard_games():
        if g["status"] == "completed" and g["id"] not in done:
            log_review(g["id"], team)


if __name__ == "__main__":
    main()
