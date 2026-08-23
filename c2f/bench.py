"""A/B one prompt against another on the games we have already played.

Every finished game left its case files in out/case_NN/ and its reviewed outcome in
out/games.jsonl, so a prompt variant can be rerun on the real invoice and settled against the
real field: what the other teams charged, what the expert paid and what it rejected. Nothing
here may see the game it is pricing, so the retrieved verdicts and the lessons block are cut
to games strictly older, exactly what the live path sees on a fresh case.

Two numbers per variant, and they answer different questions:

  accuracy  median |log(median / t_lo)| over items the field proved covered, plus the bias and
            the same on lines above 600 EUR, where the voices' errors correlate and the money
            is. Free of the pricing rule, so it measures the assessment alone.
  money     income minus cost under c2f/pricing.decide, settled by c2f/backtest against the
            field. A blank calibration is applied because c2f/calibrate.py isolates prompt
            versions and a candidate prompt has no played outcomes yet. This matches its first
            live run without carrying residuals from the prompt it replaces.

Raw voice output is cached per variant and game under out/bench/, so a rerun costs nothing
and a crash loses no calls.

  uv run python -m c2f.bench base shipped           both prompts on every reviewed game
  uv run python -m c2f.bench --games 35 37 shipped  a subset
  uv run python -m c2f.bench --report base shipped  table from the cache only
"""

import argparse
import json
import math
import statistics
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from c2f import accept, backtest, calibrate, pricing
from c2f import assess as assess_mod
from c2f import case as case_io
from c2f.models import Case, Estimate, LineItem
from c2f.paths import runs_path

OUT = Path("out/bench")
CASES = Path("out")
BIG = 600.0  # a line above this is where the shared voice errors cost real money
WORKERS = 2  # games priced at once; each one is already four parallel LLM calls,
# and Gemini answers 429 above that, which silently swaps voices for the slow fallback

Variant = Callable[[Case, list[LineItem], int], list[Estimate]]


def base(case: Case, items: list[LineItem], game: int) -> list[Estimate]:
    """The prompt before this branch: tail of the verdict log, invoice in the middle."""
    return assess_mod.voices(case, items, assess_mod.lessons_block(game), items_last=False)


def shipped(case: Case, items: list[LineItem], game: int) -> list[Estimate]:
    """What c2f/run.py sends today: per-line verdicts, invoice after policy and price table."""
    return assess_mod.assess(case, items, before=game)


VARIANTS: dict[str, Variant] = {"base": base, "shipped": shipped}

# Prompt experiments. INSTRUCTIONS is one string and a variant replaces it wholesale, so the
# swap happens once per variant in run() rather than inside a worker: the two games a variant
# prices at once must not race each other on the module constant.
#
# Measured on games 55 to 75, and the result is the noise floor rather than either prompt:
#
#   variant    med|log|    bias   big|log|   cross        net
#   now           0.175  -0.084      0.529      20    170,369
#   now2          0.196  -0.068      0.520      22    162,938
#   bundle        0.162  -0.045      0.428      22    213,868
#   bundle2       0.196  -0.042      0.489      25    178,943
#
# The same prompt sampled twice moves the settled net by 7,431; the same variant sampled twice
# moves it by 34,925. A one-run A/B over 21 games cannot resolve anything below about 35,000
# EUR, which is most of what a prompt edit is worth, so run each arm twice before believing a
# money number. The per-item accuracy columns are steadier: `bias` separates cleanly here
# (-0.076 mean against -0.044) and `big|log|` weakly, both in the bundle clause's favour.
#
# The clause still does not do what it was written for. On the five contents lines it targets:
# g68p1 275 -> 275 (t_lo 1,555), g68p2 110 -> 110 (499), g68p3 182 -> 110 (855, worse),
# g68p4 120 -> 190 (2,234), g66p1 497 -> 899 (2,207). The voices are not misreading the scope
# of those lines, they price household contents an order of magnitude under what this expert
# pays, and telling them the line is a bundle does not reach it.
UPGRADE_OLD = """\
   Upgrades and betterment ("premium", "high-quality", "upgrade to") of a damaged building
   part ARE covered, but only at the price of the cheapest standard-grade equivalent of
   what was there before (e.g. basic ceramic tiles, softwood skirting); price them
   accordingly."""
UPGRADE_NEW = """\
   Upgrades and betterment ("premium", "high-quality", "upgrade to") ARE covered. Price the
   item at the grade the invoice names; do not substitute a cheaper standard-grade
   equivalent of what was there before."""
BUNDLE_OLD = """\
2. the fair gross total price in EUR (incl. VAT) for the whole line item (quantity times
   unit price) that a claims expert would accept as the MAXIMUM reasonable amount: median,
   10% and 90% quantile."""
BUNDLE_NEW = """\
2. the fair gross total price in EUR (incl. VAT) for the whole line item (quantity times
   unit price) that a claims expert would accept as the MAXIMUM reasonable amount: median,
   10% and 90% quantile. A line whose description names a category or a group of
   contents rather than one article ("clothing and personal effects", "household contents",
   "several everyday pieces of jewellery") claims the whole group: price the entire holding
   the description covers, not one representative object. A quantity of 1 on such a line
   means one claim, not one item."""


def _edit(*pairs: tuple[str, str]) -> str:
    text = assess_mod.INSTRUCTIONS
    for old, new in pairs:
        if old not in text:
            raise SystemExit(f"prompt variant no longer matches INSTRUCTIONS: {old[:60]!r}")
        text = text.replace(old, new)
    return text


def instructions(variant: str) -> str | None:
    """The INSTRUCTIONS a variant runs with, or None to leave the shipped prompt alone."""
    if variant == "now":
        return None
    if variant in ("bundle", "bundle2"):
        return _edit((BUNDLE_OLD, BUNDLE_NEW))
    if variant == "upgrade":
        return _edit((UPGRADE_OLD, UPGRADE_NEW))
    if variant == "both":
        return _edit((BUNDLE_OLD, BUNDLE_NEW), (UPGRADE_OLD, UPGRADE_NEW))
    return None


# now2 and bundle2 rerun their twin unchanged: one prompt sampled twice is the noise floor
# a single-run A/B has to clear before any difference between two prompts means anything.
VARIANTS.update(dict.fromkeys(("now", "now2", "bundle", "bundle2", "upgrade", "both"), shipped))


def case_dirs() -> dict[int, Path]:
    """Game id to the decrypted case directory, from the submission receipt each run wrote."""
    out = {}
    for receipt in sorted(CASES.glob("case_*/submission-receipt.json")):
        rows = json.loads(receipt.read_text())
        if rows:
            out[rows[0]["game_id"]] = receipt.parent / "files"
    return out


def invoice_items() -> dict[int, list[LineItem]]:
    """The line items the live pipeline extracted, so a bench run costs no extraction call."""
    out = {}
    for line in runs_path().read_text().splitlines():
        run = json.loads(line)
        if run.get("game_id") and run.get("items"):
            out[run["game_id"]] = [LineItem(**i) for i in run["items"]]
    return out


def playable(games: list[int] | None) -> list[int]:
    """Games with a reviewed outcome, a case on disk and the items we priced."""
    reviewed = {r.game for r in backtest.load()}
    ids = sorted(reviewed & case_dirs().keys() & invoice_items().keys())
    return [g for g in ids if not games or g in games]


def price(variant: str, game: int, dirs: dict[int, Path], items: dict[int, list[LineItem]]):
    """Estimates of one variant on one game, cached on disk."""
    cached = OUT / variant / f"{game}.json"
    if cached.exists():
        return [Estimate(**e) for e in json.loads(cached.read_text())]
    case = case_io.load(dirs[game], case_id=str(game))
    estimates = VARIANTS[variant](case, items[game], game)
    cached.parent.mkdir(parents=True, exist_ok=True)
    cached.write_text(json.dumps([e.model_dump() for e in estimates]))
    return estimates


def run(variant: str, games: list[int]) -> None:
    dirs, items = case_dirs(), invoice_items()
    todo = [g for g in games if not (OUT / variant / f"{g}.json").exists()]
    print(f"{variant}: {len(games) - len(todo)} cached, pricing {len(todo)}")
    text, shipped_text = instructions(variant), assess_mod.INSTRUCTIONS
    if text:
        assess_mod.INSTRUCTIONS = text
    try:
        with ThreadPoolExecutor(WORKERS) as ex:
            for game, _ in zip(
                todo, ex.map(lambda g: price(variant, g, dirs, items), todo), strict=True
            ):
                print(f"  {variant} game {game} done")
    finally:
        assess_mod.INSTRUCTIONS = shipped_text


def settle(rows: list[backtest.Item], estimates: dict[int, list[Estimate]]) -> dict:
    """Income minus cost of a variant's estimates, priced per game and settled by the field.

    Candidate prompts start with a blank calibration cohort. Applying Calibration still mirrors
    the live path's trade normalisation and sigma floor. The field model excludes this game.
    """
    income = cost = 0.0
    per_game: dict[int, float] = {}
    for game in sorted({r.game for r in rows}):
        field = accept.fit(exclude_game=game)
        here = [r for r in rows if r.game == game]
        by_position = {e.position: e for e in estimates.get(game, [])}
        cal = calibrate.Calibration()
        priced = [
            cal.apply(
                by_position[r.position],
                LineItem(
                    position=r.position,
                    description=r.description,
                    quantity=r.quantity,
                    unit=r.unit,
                ),
            )
            for r in here
            if r.position in by_position
        ]
        subs = {s.position: s for s in pricing.decide(priced, cal.spread)}
        for item in here:
            sub = subs.get(item.position)
            a, b = (sub.charge, sub.limit) if sub else (0.0, 0.0)
            got, paid = backtest.income(a, item, field), backtest.cost(b, item)
            income, cost = income + got, cost + paid
            per_game[game] = per_game.get(game, 0.0) + got - paid
    return {"income": income, "cost": cost, "net": income - cost, "per_game": per_game}


def accuracy(rows: list[backtest.Item], estimates: dict[int, list[Estimate]]) -> dict:
    """Per-line error of the medians against the bounds the field proved."""
    errors, big, crossings, uncovered_hits, uncovered = [], [], 0, 0, 0
    for item in rows:
        est = {e.position: e for e in estimates.get(item.game, [])}.get(item.position)
        if not est or est.median <= 0:
            continue
        if item.t_lo > 0:
            residual = math.log(est.median / item.t_lo)
            errors.append(residual)
            if item.t_lo >= BIG:
                big.append(residual)
            if item.t_hi and est.median > item.t_hi:
                crossings += 1
        elif item.t_hi is not None:
            uncovered += 1
            uncovered_hits += est.p_covered < pricing.CHARGE_MIN_P_COVERED
    return {
        "n": len(errors),
        "abs": statistics.median([abs(e) for e in errors]) if errors else 0.0,
        "bias": statistics.mean(errors) if errors else 0.0,
        "big_n": len(big),
        "big_abs": statistics.median([abs(e) for e in big]) if big else 0.0,
        "crossings": crossings,
        "uncovered": f"{uncovered_hits}/{uncovered}",
    }


def report(variants: list[str], games: list[int]) -> None:
    """Only games every variant priced: a missing game would score as charging nothing."""
    games = [g for g in games if all((OUT / v / f"{g}.json").exists() for v in variants)]
    rows = [r for r in backtest.load() if r.game in games]
    print(f"\n{len(rows)} items over {len(games)} games\n")
    header = (
        f"{'variant':<12}{'n':>5}{'med|log|':>10}{'bias':>8}{'big n':>7}{'big|log|':>10}"
        f"{'cross':>7}{'unc.':>8}{'income':>11}{'cost':>11}{'net':>11}"
    )
    print(header)
    baseline = None
    for name in variants:
        estimates = {
            g: [Estimate(**e) for e in json.loads((OUT / name / f"{g}.json").read_text())]
            for g in games
            if (OUT / name / f"{g}.json").exists()
        }
        a, m = accuracy(rows, estimates), settle(rows, estimates)
        delta = "" if baseline is None else f"{m['net'] - baseline:>+11.0f}"
        baseline = m["net"] if baseline is None else baseline
        print(
            f"{name:<12}{a['n']:>5}{a['abs']:>10.3f}{a['bias']:>+8.3f}{a['big_n']:>7}"
            f"{a['big_abs']:>10.3f}{a['crossings']:>7}{a['uncovered']:>8}"
            f"{m['income']:>11.0f}{m['cost']:>11.0f}{m['net']:>11.0f}{delta}"
        )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("variants", nargs="+", choices=sorted(VARIANTS))
    parser.add_argument("--games", type=int, nargs="*")
    parser.add_argument("--report", action="store_true", help="table from the cache only")
    args = parser.parse_args()
    games = playable(args.games)
    if not args.report:
        for name in args.variants:
            run(name, games)
    report(args.variants, games)


if __name__ == "__main__":
    main()
