import json
import math
from collections import defaultdict
from pathlib import Path

SP = "out"
DATA = Path(__file__).resolve().parent.parent / "data"
raw_file = (
    Path(f"{SP}/raw_games.json")
    if Path(f"{SP}/raw_games.json").exists()
    else Path(f"{SP}/raw_games_1-5.json")
)
raw = json.load(raw_file.open()) if raw_file.exists() else {}
US = "Codacabana"
runs_file = Path("out/runs.jsonl") if Path("out/runs.jsonl").exists() else DATA / "runs.jsonl"
runs = {}
if runs_file.exists():
    for line in runs_file.read_text().splitlines():
        if line.strip():
            r = json.loads(line)
            if "estimates" in r:
                runs[r["game_id"]] = r


def charges(rows, team):
    by_item = defaultdict(list)
    for t in rows:
        if t["issuer"] == team:
            by_item[t["line_item_index"]].append(t)
    out = {}
    for p, txs in by_item.items():
        paid = max(t["amount"] for t in txs)
        rejected = [t for t in txs if not t["accepted"]]
        accepted = [t for t in txs if t["accepted"]]
        if not rejected:
            verdict, a = "zero", 0.0
        elif any(t["amount"] > 0 for t in rejected):
            verdict, a = "fair", paid
        else:
            verdict, a = "fraud", paid or None
        # cap observation: accepted fraud paid less than a? amounts among accepted rows
        amts = sorted({t["amount"] for t in accepted})
        out[p] = {
            "a": a,
            "verdict": verdict,
            "n_acc": len(accepted),
            "acc": [t["reviewer"] for t in accepted],
            "amts": amts,
        }
    return out


prev = {}
report = {}
for gid in map(str, range(1, 6)):
    g = raw[gid]
    st = {s["team_name"]: s for s in g["standings"]}
    per_game = {}
    teams = {}
    lo = defaultdict(float)
    hi = defaultdict(lambda: math.inf)
    items_all = set()
    for t, rows in g["tx"].items():
        it = charges(rows, t)
        items_all |= set(it)
        teams[t] = it
        for p, x in it.items():
            if x["verdict"] == "fair":
                lo[p] = max(lo[p], x["a"])
            elif x["verdict"] == "fraud" and x["a"]:
                hi[p] = min(hi[p], x["a"])
    # our run
    run = runs.get(int(gid))
    sub = {s["position"]: s for s in run["submission"]} if run else {}
    est = {e["position"]: e for e in run["estimates"]} if run else {}
    desc = {i["position"]: i["description"] for i in run["items"]} if run else {}
    for p, x in teams[US].items():
        if x["a"] is None and p in sub:
            x["a"] = sub[p]["charge"]
    # reviewer inference: per reviewer, per item: max accepted charge, min rejected charge
    rev = defaultdict(
        lambda: defaultdict(
            lambda: {
                "acc_max": 0.0,
                "rej_min": math.inf,
                "pen": 0.0,
                "wrong": 0.0,
                "n_pen": 0,
                "n_wrong": 0,
            }
        )
    )
    for issuer, it in teams.items():
        for p, x in it.items():
            if x["verdict"] == "zero" or x["a"] is None:
                continue
            a = x["a"]
            for t in teams:
                if t == issuer:
                    continue
                r = rev[t][p]
                if t in x["acc"]:
                    r["acc_max"] = max(r["acc_max"], a)
                    if x["verdict"] == "fraud":
                        r["wrong"] += a
                        r["n_wrong"] += 1
                else:
                    r["rej_min"] = min(r["rej_min"], a)
                    if x["verdict"] == "fair":
                        r["pen"] += 0.5 * a
                        r["n_pen"] += 1
    for t in teams:
        inc = sum(
            x["a"] * (len(teams) - 1) for x in teams[t].values() if x["verdict"] == "fair"
        ) + sum((x["a"] or 0) * x["n_acc"] for x in teams[t].values() if x["verdict"] == "fraud")
        fairpaid = sum(
            x["a"]
            for it2 in teams.values()
            for x in it2.values()
            if x["verdict"] == "fair" and it2 is not teams[t]
        )
        pen = sum(r["pen"] for r in rev[t].values())
        wrong = sum(r["wrong"] for r in rev[t].values())
        per_game[t] = {
            "income": inc,
            "costs": fairpaid + pen + wrong,
            "net": inc - fairpaid - pen - wrong,
        }
    for t in teams:
        inc = sum(
            x["a"] * (len(teams) - 1) for x in teams[t].values() if x["verdict"] == "fair"
        ) + sum((x["a"] or 0) * x["n_acc"] for x in teams[t].values() if x["verdict"] == "fraud")
        fairpaid = sum(
            x["a"]
            for t2, it2 in teams.items()
            for x in it2.values()
            if x["verdict"] == "fair" and t2 != t
        )
        pen = sum(r["pen"] for r in rev[t].values())
        wrong = sum(r["wrong"] for r in rev[t].values())
        per_game[t] = {
            "income": inc,
            "costs": fairpaid + pen + wrong,
            "net": inc - fairpaid - pen - wrong,
        }
    report[gid] = {
        "per_game": per_game,
        "teams": teams,
        "lo": dict(lo),
        "hi": {p: (None if v == math.inf else v) for p, v in hi.items()},
        "rev": {
            t: {p: {k: (None if v == math.inf else v) for k, v in r.items()} for p, r in d.items()}
            for t, d in rev.items()
        },
        "sub": sub,
        "est": est,
        "desc": desc,
        "n_items": len(items_all),
    }
json.dump(report, open(f"{SP}/report.json", "w"), default=str)

# ---------- print ----------
for gid, R in report.items():
    pg = R["per_game"]
    print(f"\n===== GAME {gid}  ({R['n_items']} items) =====")
    print(
        f"{'team':<20}{'fair':>8}{'fraudPd':>8}{'#fraud':>7}{'income':>9}{'costs':>9}{'net':>9}{'pen':>8}{'wrong':>8}"
    )
    for t in sorted(R["teams"], key=lambda t: -pg[t]["net"]):
        it = R["teams"][t]
        fair = sum(x["a"] for x in it.values() if x["verdict"] == "fair")
        fraud_paid = sum((x["a"] or 0) * x["n_acc"] for x in it.values() if x["verdict"] == "fraud")
        nf = sum(1 for x in it.values() if x["verdict"] == "fraud")
        pen = sum(r["pen"] for r in R["rev"][t].values())
        wrong = sum(r["wrong"] for r in R["rev"][t].values())
        print(
            f"{t:<20}{fair:>8.0f}{fraud_paid:>8.0f}{nf:>7}{pg[t]['income']:>9.0f}"
            f"{pg[t]['costs']:>9.0f}{pg[t]['net']:>9.0f}{pen:>8.0f}{wrong:>8.0f}"
        )
    print(
        f"\n{'pos':>3} {'ours_a':>8} {'ours_b':>8} {'v':<5} {'med':>7}"
        f" {'pcov':>5} {'t_lo':>8} {'t_hi':>8}"
        f" {'e404_a':>8} {'e404v':<5} {'best_fair':>9} by      description"
    )
    for p in sorted(set(R["lo"]) | set(R["hi"]) | set(R["teams"][US]), key=int):
        o = R["teams"][US].get(p, {"a": 0, "verdict": "zero"})
        e = R["teams"]["error404 ai"].get(p, {"a": 0, "verdict": "zero"})
        best = max(
            (
                (x["a"], t)
                for t, it in R["teams"].items()
                for q, x in it.items()
                if q == p and x["verdict"] == "fair"
            ),
            default=(0, ""),
        )
        est = R["est"].get(p, {}) if R["est"] else {}
        sub = R["sub"].get(p, {}) if R["sub"] else {}
        hi = R["hi"].get(p)
        lo = R["lo"].get(p, 0)
        print(
            f"{p:>3} {o['a'] or 0:>8.2f} {sub.get('limit', 0) or 0:>8.2f} {o['verdict']:<5}"
            f" {est.get('median', 0) or 0:>7.0f}"
            f" {est.get('p_covered', 0) or 0:>5.2f} {lo:>8.2f}"
            f" {hi if hi is None else round(hi, 2)!s:>8} {e['a'] or 0:>8.2f} {e['verdict']:<5}"
            f" {best[0]:>9.2f} {best[1][:7]:<7} {R['desc'].get(p, '')[:45]}"
        )
