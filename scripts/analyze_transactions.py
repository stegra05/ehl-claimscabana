"""Where our money actually goes, straight from the leaderboard transactions.

Needs no local state: it refetches every completed game from the public endpoint, so it
runs on a clean clone. Splits the reviewer-side cost into the two things that are NOT the
same mistake:

  accepted        we said yes and paid the charge. Unavoidable cost of doing business,
                  except where the charge was fraud we should have caught.
  penalty         we said no and still had to pay, because the charge was fair. `amount`
                  on such a row is the CHARGE a, not the settlement, so the cost is 1.5a
                  and the 0.5a excess is the avoidable part. Verified against every row
                  whose issuer charge is recoverable from data/games.jsonl.
  correct reject  we said no and paid nothing. Includes teams that never submitted
                  (a = 0), so this column flatters us.

The issuer side is one number per game because a fraud charge nobody paid shows amount 0
and its `a` is invisible in team-scoped rows -- see c2f/review.py.

  uv run python scripts/analyze_transactions.py
"""

from c2f import api, eval_client

TEAM = eval_client.TEAM


def completed_games() -> list[int]:
    return [g["id"] for g in api.leaderboard_games() if g["status"] == "completed"]


def main() -> None:
    games = completed_games()
    print(
        f"{'game':>4} {'items':>5} | {'income':>8} {'accepted':>9} {'PENALTY':>9} {'net':>9} "
        f"| {'wrong rejects':>13} {'waste':>8}"
    )
    tot = {"income": 0.0, "accepted": 0.0, "penalty": 0.0, "wrong": 0}
    for gid in games:
        rows = eval_client.fetch_transactions(gid)
        issued = [r for r in rows if r["issuer"] == TEAM]
        reviewed = [r for r in rows if r["reviewer"] == TEAM]
        income = sum(r["amount"] for r in issued)
        accepted = sum(r["amount"] for r in reviewed if r["accepted"])
        penalised = [r for r in reviewed if not r["accepted"] and r["amount"] > 0]
        penalty = 1.5 * sum(r["amount"] for r in penalised)  # amount is a; we pay 1.5a
        items = len({r["line_item_index"] for r in rows})
        tot["income"] += income
        tot["accepted"] += accepted
        tot["penalty"] += penalty
        tot["wrong"] += len(penalised)
        print(
            f"{gid:>4} {items:>5} | {income:>8.0f} {accepted:>9.0f} {penalty:>9.0f} "
            f"{income - accepted - penalty:>9.0f} | {len(penalised):>13} {penalty / 3:>8.0f}"
        )
    cost = tot["accepted"] + tot["penalty"]
    print(f"\ntotal income {tot['income']:.0f}   cost {cost:.0f}   net {tot['income'] - cost:.0f}")
    print(
        f"wrongful-reject penalty {tot['penalty']:.0f} = "
        f"{tot['penalty'] / cost * 100:.1f}% of cost, over {tot['wrong']} charges"
    )
    print(f"avoidable waste (the 0.5a excess alone): {tot['penalty'] / 3:.0f}")
    print(
        "note: raising b does NOT recover this -- see scripts/sweep_limit.py, which shows a "
        "looser b costs more."
    )


if __name__ == "__main__":
    main()
