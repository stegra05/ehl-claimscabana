"""Accuracy test on synthetic cases with known t.

Generates cases from data/prices.csv (t = median gross price times quantity), stated values
(t = stated value, or the policy cap if lower) and deliberately uncovered items (t = 0).
Runs the real pipeline (parser + Gemini + pricing) and reports coverage accuracy, price
error, interval calibration and the money our a/b would make against the true t.

Run: uv run python -m c2f.evaluate [--n 6]
"""

import argparse
import csv
import math
import random
from pathlib import Path

import pymupdf

from c2f import case as case_io
from c2f.assess import PRICES, assess
from c2f.extract import extract
from c2f.models import Estimate, Submission
from c2f.pricing import decide

COLS = {"POS.": 51, "DESCRIPTION": 84, "AMOUNT": 380, "UNIT": 430, "TOTAL": 515}
OUT = Path("out/synthetic")  # generated case PDFs: scratch, never the tracked eval state

WATER_POLICY = """WOHNGEBAEUDEVERSICHERUNG - VERSICHERUNGSBEDINGUNGEN
1. Versicherte Gefahren: Leitungswasser, Sturm, Hagel, Feuer.
2. Versichert sind Reparaturkosten zur Wiederherstellung des Zustands vor dem Schaden zu
ortsueblichen Preisen (brutto inkl. MwSt). Nicht versichert: Verbesserungen, Arbeiten an
nicht beschaedigten Raeumen, Verschleiss, unterlassene Instandhaltung.
3. Keine Selbstbeteiligung."""

CONTENTS_POLICY = """HOME CONTENTS INSURANCE - POLICY CONDITIONS
1. Insured events: fire, burglary, escape of water.
2. Indemnity: replacement value, up to EUR {cap} per single item.
3. Not covered: cash, items left outdoors, wear and tear.
4. No deductible."""

UNCOVERED_ROOMS = ["Wohnzimmer", "Schlafzimmer", "Flur"]


def load_prices() -> list[dict]:
    with PRICES.open() as f:
        return [r for r in csv.DictReader(f) if r["unit"] != "pct" and r["trade"] != "kfz"]


def make_water_case(rng: random.Random, prices: list[dict], name: str) -> tuple[Path, list]:
    """Items from the price table; one item in an unaffected room (t = 0)."""
    rows, truth = [], []
    room = rng.choice(["Kueche", "Bad"])
    other = rng.choice(UNCOVERED_ROOMS)
    picks = rng.sample(
        [
            p
            for p in prices
            if p["trade"] in ("maler", "bodenleger", "trocknung", "sanitaer", "allgemein")
        ],
        4,
    )
    for i, p in enumerate(picks, 1):
        qty = {
            "m2": rng.choice([8, 12, 18, 24]),
            "h": rng.choice([2, 3, 5]),
            "Tag": rng.choice([5, 7, 10]),
            "lfm": 14,
            "Stk": 1,
            "t": 1,
        }.get(p["unit"], 1)
        rows.append((str(i), f"{p['item']} {room}", str(qty), p["unit"]))
        truth.append(float(p["median"]) * qty)
    bad = rng.choice([p for p in prices if p["trade"] == "maler" and p["unit"] == "m2"])
    rows.append((str(len(rows) + 1), f"{bad['item']} {other}", "20", "m2"))
    truth.append(0.0)
    desc = (
        f"Rohrbruch im {room}. Wasser ist in Boden und Wand gelaufen, "
        f"{room} betroffen. {other} und alle anderen Raeume sind nicht betroffen."
    )
    return write_case(name, WATER_POLICY, desc, rows), truth


def make_contents_case(rng: random.Random, name: str) -> tuple[Path, list]:
    """Stated values, one above the cap, one left outdoors (t = 0)."""
    cap = rng.choice([500, 800, 1000])
    items = [
        ("Laptop", rng.choice([699, 1299, 1899])),
        ("Headphones", rng.choice([149, 249, 349])),
        ("Camera", rng.choice([450, 890, 1500])),
    ]
    rows, truth, parts = [], [], []
    for i, (item, value) in enumerate(items, 1):
        rows.append((str(i), f"{item} replacement", "1", "unit"))
        truth.append(float(min(value, cap)))
        parts.append(f"a {item.lower()} worth EUR {value}")
    rows.append((str(len(rows) + 1), "Garden chair replacement", "1", "unit"))
    truth.append(0.0)
    desc = (
        "Burglary while away, police report filed. Stolen from the flat: "
        + ", ".join(parts)
        + ". The burglars also took a garden chair worth EUR 120 from the garden."
    )
    return write_case(name, CONTENTS_POLICY.format(cap=cap), desc, rows), truth


def write_case(name: str, policy: str, desc: str, rows: list) -> Path:
    d = OUT / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "policy.txt").write_text(policy)
    (d / "description.txt").write_text(desc)
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((45, 250), "ITEMS")
    for text, x in COLS.items():
        page.insert_text((x, 272), text)
    y = 295
    for row in rows:
        for cell, x in zip(row, COLS.values(), strict=False):
            page.insert_text((x, y), cell)
        y += 14
    page.insert_text((45, 820), "Created on 22 Aug 2026")
    doc.save(d / "invoices.pdf")
    return d


def settle(sub: Submission, t: float, opp_a: float, opp_b: float) -> float:
    """Our net against one opponent that charges opp_a and accepts up to opp_b."""
    income = sub.charge if sub.charge <= t else (sub.charge if sub.charge <= opp_b else 0.0)
    if opp_a <= t:
        cost = opp_a if opp_a <= sub.limit else 1.5 * opp_a
    else:
        cost = opp_a if opp_a <= sub.limit else 0.0
    return income - cost


def main(n: int) -> None:
    rng = random.Random(0)
    prices = load_prices()
    cases = []
    for i in range(n):
        if i % 2 == 0:
            cases.append(make_water_case(rng, prices, f"water_{i}"))
        else:
            cases.append(make_contents_case(rng, f"contents_{i}"))
    rows = []
    for d, truth in cases:
        case = case_io.load(d)
        items = extract(case)
        ests = assess(case, items)
        subs = decide(ests)
        for it, e, s, t in zip(items, ests, subs, truth, strict=True):
            rows.append((d.name, it.description, t, e, s))
    report(rows)


def report(rows: list[tuple[str, str, float, Estimate, Submission]]) -> None:
    cov_ok = sum((e.p_covered >= 0.5) == (t > 0) for _, _, t, e, _ in rows)
    covered = [(t, e, s) for _, _, t, e, s in rows if t > 0]
    log_err = [math.log(e.median / t) for t, e, _ in covered if e.median > 0]
    inside = sum(
        e.median * math.exp(-1.2816 * e.sigma) <= t <= e.median * math.exp(1.2816 * e.sigma)
        for t, e, _ in covered
    )
    fair = sum(s.charge <= t for t, _, s in covered)
    net = sum(settle(s, t, 0.9 * t, 1.05 * t) for _, _, t, _, s in rows)
    ideal = sum(t - 0.9 * t for _, _, t, _, _ in rows)
    head = ("case", "item", "t", "p_cov", "median", "sig", "a", "b")
    print(f"{head[0]:<12} {head[1]:<40} " + " ".join(f"{h:>7}" for h in head[2:]))
    for name, desc, t, e, s in rows:
        flag = "" if (e.p_covered >= 0.5) == (t > 0) else "  <- coverage"
        vals = (t, e.p_covered, e.median, e.sigma, s.charge, s.limit)
        print(f"{name:<12} {desc[:40]:<40} " + " ".join(f"{v:>7.2f}" for v in vals) + flag)
    print(f"\ncoverage accuracy      {cov_ok}/{len(rows)}")
    if log_err:
        bias = sum(log_err) / len(log_err)
        spread = (sum((x - bias) ** 2 for x in log_err) / len(log_err)) ** 0.5
        print(f"price log error        bias {bias:+.2f}, spread {spread:.2f} (target <= 0.2)")
        print(f"80% interval coverage  {inside}/{len(covered)} (target ~80%)")
        print(f"charge fair (a <= t)   {fair}/{len(covered)}")
    print(f"net vs fair opponent   {net:.0f} of ideal {ideal:.0f} ({net / ideal:.0%})")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--n", type=int, default=6)
    main(p.parse_args().n)
