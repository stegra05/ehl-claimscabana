"""Benchmark assessment strategies on finished games with leaderboard ground truth.

For every reviewed game in out/games.jsonl we know per item the verdict of our charge, the
t bounds (t_lo = highest fair charge by anyone, t_hi = lowest fraud charge) and every
incoming charge with its verdict. A strategy maps (case, items) to Estimates; we price them
with the live pricing rule and settle against the real field:

  income  16 a P_fair + 16 a r(a) (1 - P_fair), where P_fair is 1 if a <= t_lo, 0 if
          a >= t_hi and 0.5 in between, and r(a) is the share of reviewers that pay a fraud
          charge of that size on that item, fitted on the other games (c2f.accept)
  cost    per incoming charge x: x if x <= b (accepted), 1.5 x if fair and rejected, else 0

No calibration shift is applied, so the numbers measure the raw assessment. Raw LLM outputs
of every run go to out/bench/<strategy>/<game>_<rep>.json for later analysis.

  uv run python -m c2f.bench base ens3 adv        run strategies on all reviewed games
  uv run python -m c2f.bench --games 1 2 base      subset of games
  uv run python -m c2f.bench --report              table from the cached runs only
"""

import argparse
import csv
import json
import math
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path
from statistics import median

from c2f import accept, calibrate, llm, variants
from c2f import case as case_io
from c2f.assess import Z90
from c2f.extract import extract
from c2f.models import Estimate, LineItem
from c2f.pricing import decide

DATA = Path(__file__).resolve().parent.parent / "data"
GAMES = Path("out/games.jsonl") if Path("out/games.jsonl").exists() else DATA / "games.jsonl"
OUT = Path("out/bench")
N_OPP = 16
RUNS = DATA / "runs.jsonl"


def truth() -> dict[int, dict]:
    games = {}
    for line in GAMES.read_text().splitlines():
        g = json.loads(line)
        games[g["game_id"]] = g
    return games


def covered_truth(it: dict) -> bool | None:
    """True if some charge was fair, False if a charge of at most 50 EUR was already fraud.

    A fraud verdict on a large charge only says t is below it, not that t is 0.
    """
    if it["t_lo"] > 0:
        return True
    if it["t_hi"] is not None and it["t_hi"] <= 50:
        return False
    return None


def price_level(it: dict) -> float:
    """What the field thought the item was worth: median of the other teams' charges.

    The anchor for how plausible a charge looks to a reviewer. Falls back to the t bounds
    when nobody charged anything on the item.
    """
    charges = [x["a"] for x in it["incoming"] if x["a"]]
    if charges:
        return float(median(charges))
    return it["t_hi"] or it["t_lo"] or 0.0


@lru_cache(maxsize=1)
def bound_ratio() -> float:
    """Geometric mean of t_hi / t_lo over items where both bounds are known.

    Twelve of 61 reviewed items were never charged high enough to be rejected, so they have
    no upper bound. Crediting half the income for any charge above t_lo there would reward
    arbitrarily large charges, so the missing bound is filled with t_lo times this ratio.
    """
    ratios = [
        math.log(it["t_hi"] / it["t_lo"])
        for g in truth().values()
        for it in g["items"]
        if it["t_lo"] > 0 and it["t_hi"]
    ]
    return math.exp(sum(ratios) / len(ratios)) if ratios else 2.0


def p_fair(it: dict, a: float) -> float:
    """Probability that a charge a is at or below t, from the bounds the field revealed.

    Certain below t_lo, impossible at or above t_hi, log-linear in between. An item nobody
    was ever paid for (t_lo = 0) counts as uncovered: no charge on it can be fair.
    """
    t_lo = it["t_lo"]
    if a <= 0 or t_lo <= 0:
        return 0.0
    if a <= t_lo:
        return 1.0
    t_hi = it["t_hi"] or t_lo * bound_ratio()
    if a >= t_hi:
        return 0.0
    return 1.0 - math.log(a / t_lo) / math.log(t_hi / t_lo)


def settle(it: dict, a: float, b: float, field: accept.Field) -> tuple[float, float, str]:
    """Income and cost of charging a and accepting up to b on one reviewed item.

    A fair charge is paid by every reviewer. A fraud charge is paid by the share of the
    field whose limit clears it, which falls as the charge leaves the item's price level.
    """
    p = p_fair(it, a)
    tag = "zero" if a <= 0 else "fair" if p >= 0.999 else "FRAUD" if p <= 0.001 else "unknown"
    income = N_OPP * a * (p + field.rate(a, price_level(it)) * (1 - p))
    cost = 0.0
    for x in it["incoming"]:
        if x["a"] is None:
            continue
        if x["a"] <= b:
            cost += x["a"]
        elif x["verdict"] == "fair":
            cost += 1.5 * x["a"]
    return income, cost, tag


def score(game: dict, ests: list[Estimate], field: accept.Field) -> dict:
    subs = {s.position: s for s in decide(ests)}
    by_pos = {e.position: e for e in ests}
    rows, income, cost, pay = [], 0.0, 0.0, 0.0
    cov_ok = cov_n = 0
    log_err = []
    for it in game["items"]:
        e, s = by_pos[it["position"]], subs[it["position"]]
        inc, c, tag = settle(it, s.charge, s.limit, field)
        # cost that any reviewer pays: accepted fair charges; subtract to isolate mistakes
        base = sum(x["a"] for x in it["incoming"] if x["a"] and x["verdict"] == "fair")
        income += inc
        cost += c
        pay += base
        truth_cov = covered_truth(it)
        if truth_cov is not None:
            cov_n += 1
            cov_ok += (e.p_covered >= 0.5) == truth_cov
        if it["t_lo"] > 0 and e.median > 0:
            log_err.append(math.log(e.median / it["t_lo"]))
        rows.append(
            {
                "position": it["position"],
                "description": it["description"],
                "truth": truth_cov,
                "t_lo": it["t_lo"],
                "t_hi": it["t_hi"],
                "p": round(e.p_covered, 2),
                "median": round(e.median, 2),
                "sigma": round(e.sigma, 2),
                "a": s.charge,
                "b": s.limit,
                "tag": tag,
                "income": round(inc, 2),
                "cost": round(c, 2),
            }
        )
    return {
        "income": round(income, 2),
        "cost": round(cost, 2),
        "mistake_cost": round(cost - pay, 2),
        "net": round(income - cost, 2),
        "cov_ok": cov_ok,
        "cov_n": cov_n,
        "log_err": log_err,
        "rows": rows,
    }


def oracle(game: dict) -> list[Estimate]:
    """Knows t_lo: charges it and accepts up to it (upper bound for any strategy)."""
    out = []
    for it in game["items"]:
        t = it["t_lo"]
        out.append(
            Estimate(
                position=it["position"],
                p_covered=1.0 if t > 0 else 0.0,
                median=t,
                sigma=0.2,
                stated_value=t if t > 0 else None,
            )
        )
    return out


def cached_estimates(game: dict) -> list[Estimate] | None:
    """The live estimates stored with ground truth, or None when that round failed."""
    if any(it.get("p_covered") is None or it.get("median") is None for it in game["items"]):
        return None
    return [
        Estimate(
            position=it["position"],
            p_covered=it["p_covered"],
            median=it["median"],
            sigma=it.get("sigma") or 0.5,
            stated_value=it.get("stated_value"),
            kind=it.get("kind") or "service",
            trade=it.get("trade") or "",
        )
        for it in game["items"]
    ]


def cached_upper_prices() -> dict[tuple[int, int], float]:
    """Largest p90 from each cached raw assessment, keyed by game and position."""
    out: dict[tuple[int, int], float] = {}
    if not RUNS.exists():
        return out
    for line in RUNS.read_text().splitlines():
        run = json.loads(line)
        game_id = run.get("game_id")
        if not game_id:
            continue
        for voice in run.get("assessment_raw") or []:
            items = voice.get("items", []) if isinstance(voice, dict) else voice
            for item in items:
                key = game_id, item["position"]
                out[key] = max(out.get(key, 0.0), item.get("price_p90") or 0.0)
    return out


def watch_tiers() -> tuple[float, float]:
    """Luxury-watch median and high from the prompt table."""
    with (DATA / "prices.csv").open() as f:
        for row in csv.DictReader(f):
            if row["item"].casefold() == "wristwatch luxury":
                return float(row["median"]), float(row["high"])
    raise ValueError("prices.csv has no Wristwatch luxury row")


def cached_product_proxy(
    game: dict, ests: list[Estimate], upper: dict[tuple[int, int], float]
) -> list[variants.ProductPrice]:
    """Offline merge sensitivity input, not a claim about the new voice's output.

    Cached p90 values exercise broad upward moves without another model call. The explicit
    premium-watch prompt fix uses the now-unambiguous luxury tier. Missing raw p90 values are
    reconstructed from the cached estimate's sigma.
    """
    _, watch_high = watch_tiers()
    items = {it["position"]: it for it in game["items"]}
    out = []
    for est in ests:
        item = items[est.position]
        maximum = upper.get(
            (game["game_id"], est.position), est.median * math.exp(Z90 * est.sigma)
        )
        desc = item["description"].casefold()
        if "watch" in desc and "premium" in desc:
            maximum = max(maximum, watch_high)
        out.append(
            variants.ProductPrice(
                position=est.position,
                concrete_object="cached upper-price proxy",
                current_retail_unit_price=(
                    maximum / item["quantity"] if (item.get("quantity") or 0) > 0 else 0.0
                ),
                gross_maximum=maximum,
                reason="offline sensitivity proxy",
            )
        )
    return out


def calibrated_scores(
    games: dict[int, dict], by_game: dict[int, list[Estimate]]
) -> dict[int, dict]:
    """Score estimates with their own leave-one-game-out calibration."""
    medians = {
        (game_id, est.position): est for game_id, ests in by_game.items() for est in ests
    }
    out = {}
    for game_id, ests in by_game.items():
        game = games[game_id]
        items = {it["position"]: it for it in game["items"]}
        cal = calibrate.calibration(exclude_game=game_id, medians=medians)
        adjusted = [
            cal.apply(
                est,
                LineItem(
                    position=est.position,
                    description=items[est.position]["description"],
                    quantity=items[est.position].get("quantity") or 0,
                    unit=items[est.position].get("unit") or "",
                ),
            )
            for est in ests
        ]
        out[game_id] = score(game, adjusted, accept.fit(exclude_game=game_id))
    return out


def merge_sensitivity(games: dict[int, dict]) -> None:
    """Offline nested-LOO net-EUR check for the merge rule and prompt-only watch fix."""
    base = {game_id: cached_estimates(game) for game_id, game in games.items()}
    base = {game_id: ests for game_id, ests in base.items() if ests is not None}
    upper = cached_upper_prices()

    watch_median, _ = watch_tiers()
    prompt_fixed = {game_id: [est.model_copy() for est in ests] for game_id, ests in base.items()}
    for game_id, ests in prompt_fixed.items():
        items = {it["position"]: it for it in games[game_id]["items"]}
        prompt_fixed[game_id] = [
            est.model_copy(update={"median": watch_median})
            if "watch" in items[est.position]["description"].casefold()
            and "premium" in items[est.position]["description"].casefold()
            and not est.stated_value
            else est
            for est in ests
        ]
    raw_base = {
        game_id: score(games[game_id], ests, accept.fit(exclude_game=game_id))
        for game_id, ests in base.items()
    }
    raw_fixed = {
        game_id: score(games[game_id], ests, accept.fit(exclude_game=game_id))
        for game_id, ests in prompt_fixed.items()
    }
    prompt_delta = sum(s["net"] for s in raw_fixed.values()) - sum(
        s["net"] for s in raw_base.values()
    )
    game_10 = ""
    if 10 in raw_fixed:
        game_10 = f" (game 10 {raw_fixed[10]['net'] - raw_base[10]['net']:+.0f})"
    print(f"prompt-only watch-tier counterfactual: {prompt_delta:+.0f} net EUR{game_10}")

    floors = (0.0, 100.0, 250.0, 500.0, 750.0, 1000.0, 1250.0, 1500.0, 2000.0)
    pivots = (100.0, 250.0, 500.0, 750.0, 1000.0, 1500.0, 2000.0, 5000.0)
    candidates: dict[tuple[float, float], dict[int, dict]] = {}
    for floor in floors:
        for pivot in pivots:
            merged = {
                game_id: variants.merge_product_prices(
                    ests,
                    cached_product_proxy(games[game_id], ests, upper),
                    floor_eur=floor,
                    pivot_eur=pivot,
                )
                for game_id, ests in base.items()
            }
            candidates[floor, pivot] = calibrated_scores(games, merged)

    base_scores = calibrated_scores(games, base)
    selected = {}
    selected_parameters = {}
    for held_out in base:
        parameter = max(
            candidates,
            key=lambda p: sum(
                result["net"]
                for game_id, result in candidates[p].items()
                if game_id != held_out
            ),
        )
        selected_parameters[held_out] = parameter
        selected[held_out] = candidates[parameter][held_out]

    fixed = candidates[
        variants.PRODUCT_MERGE_FLOOR_EUR, variants.PRODUCT_MERGE_PIVOT_EUR
    ]
    base_net = sum(result["net"] for result in base_scores.values())
    loo_net = sum(result["net"] for result in selected.values())
    fixed_net = sum(result["net"] for result in fixed.values())
    print(
        f"cached maximum proxy, nested LOO: base {base_net:.0f}, merge {loo_net:.0f}, "
        f"delta {loo_net - base_net:+.0f} net EUR"
    )
    counts: dict[tuple[float, float], int] = defaultdict(int)
    for parameter in selected_parameters.values():
        counts[parameter] += 1
    print(
        "nested LOO selections: "
        + ", ".join(
            f"floor={floor:.0f}/pivot={pivot:.0f} x{count}"
            for (floor, pivot), count in sorted(counts.items(), key=lambda x: -x[1])
        )
    )
    print(
        f"fixed floor={variants.PRODUCT_MERGE_FLOOR_EUR:.0f}, "
        f"pivot={variants.PRODUCT_MERGE_PIVOT_EUR:.0f}: {fixed_net:.0f}, "
        f"delta {fixed_net - base_net:+.0f} net EUR"
    )
    for game_id in (game_id for game_id in (8, 10, 17) if game_id in fixed):
        print(
            f"game {game_id}: base {base_scores[game_id]['net']:.0f}, "
            f"fixed {fixed[game_id]['net']:.0f}, "
            f"delta {fixed[game_id]['net'] - base_scores[game_id]['net']:+.0f}"
        )


def run(strategy: str, game: dict, rep: int) -> dict:
    path = OUT / strategy / f"{game['game_id']}_{rep}.json"
    if path.exists():
        return json.loads(path.read_text())
    case_dir = Path(f"out/case_{game['game_id']:02d}/files")
    case = case_io.load(case_dir, f"case_{game['game_id']:02d}")
    items = extract(case)
    llm.drain_calls()
    t0 = time.perf_counter()
    if strategy == "oracle":
        ests = oracle(game)
    else:
        ests = variants.STRATEGIES[strategy](case, items, game["game_id"])
    seconds = round(time.perf_counter() - t0, 2)
    rec = {
        "strategy": strategy,
        "game_id": game["game_id"],
        "rep": rep,
        "seconds": seconds,
        "llm_calls": llm.drain_calls(),
        "estimates": [e.model_dump() for e in ests],
        "score": score(game, ests, accept.fit(exclude_game=game["game_id"])),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rec, indent=1))
    return rec


def variant_estimates(strategy: str) -> calibrate.Medians:
    """Every cached estimate of one strategy (first rep), keyed by game and position."""
    out: calibrate.Medians = {}
    for p in sorted((OUT / strategy).glob("*_0.json")):
        r = json.loads(p.read_text())
        for e in r["estimates"]:
            out[r["game_id"], e["position"]] = Estimate(**e)
    return out


def report(strats: list[str], games: dict[int, dict], calibrated: bool = False) -> None:
    print(
        f"{'strategy':<12} {'game':>4} {'rep':>3} {'net':>8} {'income':>8} {'mist':>7} "
        f"{'cov':>6} {'bias':>6} {'fraud':>5} {'sec':>5}"
    )
    agg: dict[str, list] = defaultdict(list)
    for s in strats:
        own = variant_estimates(s) if calibrated else None
        for gid in sorted(games):
            for p in sorted((OUT / s).glob(f"{gid}_*.json")):
                r = json.loads(p.read_text())
                ests = [Estimate(**e) for e in r["estimates"]]
                if calibrated:
                    cal = calibrate.calibration(exclude_game=gid, medians=own)
                    by_pos = {it["position"]: it for it in games[gid]["items"]}
                    ests = [
                        cal.apply(
                            e,
                            LineItem(
                                position=e.position,
                                description=by_pos.get(e.position, {}).get("description", ""),
                                quantity=by_pos.get(e.position, {}).get("quantity") or 0,
                                unit=by_pos.get(e.position, {}).get("unit") or "",
                            ),
                        )
                        for e in ests
                    ]
                # rescore: the cached score may be stale
                sc = score(games[gid], ests, accept.fit(exclude_game=gid))
                bias = sum(sc["log_err"]) / len(sc["log_err"]) if sc["log_err"] else float("nan")
                fraud = sum(row["tag"] == "FRAUD" for row in sc["rows"])
                print(
                    f"{s:<12} {gid:>4} {r['rep']:>3} {sc['net']:>8.0f} {sc['income']:>8.0f} "
                    f"{sc['mistake_cost']:>7.0f} {sc['cov_ok']:>2}/{sc['cov_n']:<3} "
                    f"{bias:>+6.2f} {fraud:>5} {r['seconds']:>5.1f}"
                )
                agg[s].append(sc)
    print()
    for s, scs in agg.items():
        n_games = len({id(x) for x in scs})
        net = sum(x["net"] for x in scs) / max(n_games, 1)
        cov = sum(x["cov_ok"] for x in scs), sum(x["cov_n"] for x in scs)
        errs = [e for x in scs for e in x["log_err"]]
        bias = sum(errs) / len(errs) if errs else float("nan")
        print(f"{s:<12} net/run {net:>8.0f}  coverage {cov[0]}/{cov[1]}  bias {bias:+.2f}")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("strategies", nargs="*")
    p.add_argument("--games", type=int, nargs="*")
    p.add_argument("--reps", type=int, default=1)
    p.add_argument("--report", action="store_true")
    p.add_argument("--rows", action="store_true", help="print per-item rows")
    p.add_argument(
        "--merge-sensitivity",
        action="store_true",
        help="offline nested-LOO net-EUR sensitivity check using cached upper prices",
    )
    p.add_argument(
        "--calibrated",
        action="store_true",
        help="apply the calibration fitted on the strategy's own runs of the other games",
    )
    a = p.parse_args()
    games = truth()
    if a.games:
        games = {g: games[g] for g in a.games}
    if a.merge_sensitivity:
        merge_sensitivity(games)
        return
    strats = a.strategies or ["oracle", *variants.STRATEGIES]
    if not a.report:
        jobs = [(s, g, r) for s in strats for g in games.values() for r in range(a.reps)]
        with ThreadPoolExecutor(4) as ex:
            recs = list(ex.map(lambda j: run(*j), jobs))
        if a.rows:
            for rec in recs:
                print(f"\n== {rec['strategy']} game {rec['game_id']} rep {rec['rep']}")
                for row in rec["score"]["rows"]:
                    print(
                        f"  {row['position']:>2} {row['description'][:38]:<38} "
                        f"truth={str(row['truth']):<5} p={row['p']:<4} med={row['median']:>8} "
                        f"t_lo={row['t_lo']:>7} a={row['a']:>8} b={row['b']:>8} {row['tag']}"
                    )
    report(strats, games, a.calibrated)


if __name__ == "__main__":
    main()
