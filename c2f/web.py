"""Pitch dashboard: serves web/ and proxies the public leaderboard API.

The leaderboard sends no CORS headers, so the browser cannot call it directly. Everything
the page needs goes through this app on one origin. Run with:

    uv run uvicorn c2f.web:app --port 8000
"""

import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np
import pymupdf
import requests
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from scipy.stats import norm

from c2f import calibrate, llm, pricing
from c2f import case as case_io
from c2f.assess import assess
from c2f.extract import extract
from c2f.models import Estimate, Opponents

TEAM = "Codacabana"
LEADERBOARD = "https://c2f.public.quantco.cloud/leaderboard/api"
ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
OUT = ROOT / "out"
CACHE_FILE = OUT / "web_cache.json"
DATA = ROOT / "data"
# The committed snapshot first, then anything the bot has written locally on top of it.
RUNS = (DATA / "runs.jsonl", OUT / "runs.jsonl")
GAMES = (DATA / "games.jsonl", OUT / "games.jsonl")
DECRYPTED = ROOT / "cases" / "cases"
# Upstream sets cache-control: max-age=5, so there is nothing to gain from polling faster.
TTL = 5.0
# Endpoints the page is allowed to reach, and whether they are scoped to our team.
FEEDS = {
    "standings": {},
    "performance": {"team": TEAM},
    "matrix": {},
    "games": {"page_size": 1000},
}

app = FastAPI(title="Claim to Fame")
_fresh: dict[str, tuple[float, Any]] = {}
# The page loads several feeds at once and each one updates the same file, so serialise the
# read-modify-write and swap the file in atomically. A half-written cache is worse than none.
_cache_lock = threading.Lock()


def _last_good() -> dict[str, Any]:
    try:
        return json.loads(CACHE_FILE.read_text())
    except (OSError, ValueError):
        return {}


def _remember(name: str, payload: Any) -> None:
    with _cache_lock:
        OUT.mkdir(parents=True, exist_ok=True)
        cache = _last_good()
        cache[name] = {"fetched": time.time(), "payload": payload}
        tmp = CACHE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(cache))
        os.replace(tmp, CACHE_FILE)


@app.get("/api/live/{name}")
def live(name: str) -> dict:
    """Fetch one leaderboard feed, falling back to the last good copy when the network is out."""
    if name not in FEEDS:
        raise HTTPException(404, f"unknown feed {name}")
    hit = _fresh.get(name)
    if hit and time.time() - hit[0] < TTL:
        return {"payload": hit[1], "stale": False, "age": round(time.time() - hit[0], 1)}
    try:
        r = requests.get(f"{LEADERBOARD}/{name}", params=FEEDS[name], timeout=8)
        r.raise_for_status()
        payload = r.json()
        _fresh[name] = (time.time(), payload)
        _remember(name, payload)
        return {"payload": payload, "stale": False, "age": 0.0}
    except Exception as e:
        saved = _last_good().get(name)
        if saved is None:
            raise HTTPException(503, f"{name} unavailable and never cached: {e!r}") from e
        return {
            "payload": saved["payload"],
            "stale": True,
            "age": round(time.time() - saved["fetched"], 1),
        }


def _lines(paths: tuple[Path, ...]) -> list[dict]:
    out = []
    for path in paths:
        if path.exists():
            out += [json.loads(x) for x in path.read_text().splitlines() if x.strip()]
    return out


def _runs() -> dict[int, dict]:
    """Every case the bot priced, keyed by game. c2f.run appends one line per case, so a later
    re-run of the same game wins. Failed runs are logged too, without a submission: skip those,
    they have no decisions to show."""
    return {rec["game_id"]: rec for rec in _lines(RUNS) if rec.get("submission")}


def _verdicts() -> dict[int, dict[int, dict]]:
    """Post-game grading from c2f.review: whether each charge came back fair or over t."""
    return {
        rec["game_id"]: {i["position"]: i for i in rec.get("items", [])} for rec in _lines(GAMES)
    }


def _played() -> dict[int, dict]:
    """Cases we can show a decision table for: recorded runs first, bundled fixtures behind."""
    shown = {}
    for f in sorted(WEB.glob("fixtures/*.json")):
        rec = json.loads(f.read_text())
        game = int(re.sub(r"\D", "", f.stem) or 0)
        shown[game] = rec | {
            "name": f"game{game}",
            "game_id": game,
            "title": f"Case {game}",
        }
    graded_games = _verdicts()
    for game, rec in _runs().items():
        graded = graded_games.get(game, {})
        priced = []
        for estimate in rec.get("priced") or rec.get("estimates") or []:
            item = graded.get(estimate["position"], {})
            priced.append(estimate | {k: item[k] for k in ("verdict", "t_lo") if k in item})
        tokens = sum(
            (c.get("input_tokens") or 0) + (c.get("output_tokens") or 0)
            for c in rec.get("llm_calls", [])
        )
        # A run record carries the decisions; a fixture may carry a written title and outcome.
        base = shown.get(game, {})
        shown[game] = (
            base
            | rec
            | {
                "name": f"game{game}",
                "title": f"Case {game}",
                "priced": priced,
                "tokens": tokens,
            }
        )
    return shown


@app.get("/api/cases")
def cases() -> dict:
    """Every tournament case we hold, in order, whether or not we have run it."""
    played = _played()
    numbered = set(played)
    if DECRYPTED.is_dir():
        numbered |= {
            int(re.sub(r"\D", "", f.name) or 0) for f in DECRYPTED.glob("case_*") if f.is_dir()
        }

    listed = []
    for game in sorted(numbered):
        rec = played.get(game)
        listed.append(
            {
                "name": f"game{game}",
                "title": f"Case {game}",
                "source": "played" if rec else "unrun",
                "items": len(rec["submission"]) if rec else None,
                "seconds": rec.get("seconds_total") if rec else None,
                "runnable": _can_run() and _case_dir(f"game{game}") is not None,
            }
        )
    return {"cases": listed, "can_run": _can_run()}


def _can_run() -> bool:
    """Running a case live needs a model key. Without one the button says so instead of failing."""
    return bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("OPENAI_KEY"))


def _case_dir(name: str) -> Path | None:
    """Where a case's documents live: the folder c2f.run decrypted into, or the shared cases
    folder. Returns None when we hold no documents for it."""
    game = _game_of(name)
    if game is None:
        return None
    case_id = f"case_{game:02d}"
    for folder in (OUT / case_id / "files", DECRYPTED / case_id):
        if folder.is_dir():
            return folder
    return None


def _documents(name: str, items: list | None = None) -> dict:
    """Policy, loss description and every invoice page, read straight off disk.

    Pages are rendered once by scripts/decrypt_cases.py, so this never rasterises a PDF.
    Case material is never committed, so this returns empty text when the folder is absent
    and the page falls back to showing the extracted line items alone.
    """
    folder = _case_dir(name)
    if folder is None:
        return {"policy": "", "description": "", "pages": [], "photos": []}

    renders = sorted(
        (folder / "_pages").glob("page*.png"),
        key=lambda f: int(re.sub(r"\D", "", f.stem) or 0),
    )
    if not renders:
        renders = case_io.render_pages(folder)

    photos = [
        f"/pages/{name}/{f.name}"
        for f in sorted(folder.rglob("*"))
        if f.is_file() and f.parent.name != "_pages" and f.suffix.lower() in case_io.IMAGE_SUFFIXES
    ]
    return {
        "policy": _read_text(folder, "policy"),
        "description": _read_text(folder, "description"),
        "pages": _label_pages(folder, [f"/pages/{name}/{f.name}" for f in renders], items or []),
        "photos": photos,
    }


def _read_text(folder: Path, stem: str) -> str:
    match = next((f for f in folder.rglob("*.txt") if stem in f.name.lower()), None)
    return match.read_text() if match else ""


def _label_pages(folder: Path, urls: list[str], items: list) -> list[dict]:
    """A case can hold several invoices from different trades. Say which is which, and which
    line items sit on each, so every position on screen is traceable to a document."""
    try:
        pdf = next(folder.glob("*.pdf"))
        doc = pymupdf.open(pdf)
    except (StopIteration, RuntimeError):
        return [{"url": u, "issuer": "", "invoice_no": "", "positions": []} for u in urls]

    labelled = []
    for i, url in enumerate(urls):
        text = doc[i].get_text() if i < len(doc) else ""
        flat = " ".join(text.split()).lower()
        issuer = re.search(r"FROM\s*\n([^\n]+)", text)
        number = re.search(r"INVOICE NO\.\s*\n(\S+)", text)
        positions = [
            it["position"]
            for it in items
            if " ".join(str(it["description"]).split()).lower()[:30] in flat
        ]
        labelled.append(
            {
                "url": url,
                "issuer": issuer.group(1).strip() if issuer else "",
                "invoice_no": number.group(1).strip() if number else "",
                "positions": positions,
            }
        )
    return labelled


@app.get("/api/cases/{name}")
def case_detail(name: str) -> dict:
    """A played case returns its recorded run. A case we have not run returns its documents
    alone, so the source invoices are visible before anyone presses run."""
    rec = _played().get(_game_of(name))
    if rec and rec["name"] == name:
        rec["documents"] = _documents(name, rec.get("items", []))
        return rec
    if _case_dir(name) is None:
        raise HTTPException(404, f"no documents on disk for {name}")
    return {
        "name": name,
        "title": f"Case {_game_of(name)}",
        "source": "unrun",
        "headline": "Not run yet. The documents below are what the engine would read.",
        "documents": _documents(name),
        "items": [],
        "priced": [],
        "submission": [],
        "stages": [],
    }


def _game_of(name: str) -> int | None:
    match = re.fullmatch(r"game(\d+)", name)
    return int(match.group(1)) if match else None


@app.post("/api/cases/{name}/run")
def run_case_live(name: str) -> dict:
    """Run the real pipeline now: parse, assess, price. No submission, nothing is logged."""
    folder = _case_dir(name)
    if folder is None:
        raise HTTPException(404, f"no documents on disk for {name}")
    if not _can_run():
        raise HTTPException(503, "No model key on this machine. Set GEMINI_API_KEY in .env.")
    t0 = time.perf_counter()
    stages: list[dict] = []

    def mark(label: str) -> None:
        stages.append({"label": label, "total": round(time.perf_counter() - t0, 2)})

    case = case_io.load(folder, name)
    mark(f"documents loaded, {len(case.image_paths)} images")
    items = extract(case)
    mark(f"{len(items)} line items extracted")
    try:
        estimates = assess(case, items)
    except Exception as e:
        raise HTTPException(502, f"The model call failed: {str(e)[:160]}") from e
    mark("coverage and price assessed")
    # Same steps as run_case: calibrate the medians on past games, then price.
    cal = calibrate.calibration()
    item_desc = {i.position: i.description for i in items}
    priced = [cal.apply(e, item_desc.get(e.position, "")) for e in estimates]
    subs = pricing.decide(priced, cal.spread)
    mark("priced against the opponent model")
    calls = llm.drain_calls()
    return {
        "name": name,
        "title": f"Case {_game_of(name)}",
        "source": "live",
        "headline": "Run just now, start to finish, on this machine.",
        "seconds_total": round(time.perf_counter() - t0, 2),
        "stages": stages,
        "documents": _documents(name, [i.model_dump() for i in items]),
        "tokens": sum((c["input_tokens"] or 0) + (c["output_tokens"] or 0) for c in calls),
        "items": [i.model_dump() for i in items],
        "priced": [e.model_dump() for e in priced],
        "submission": [s.model_dump() for s in subs],
    }


@app.get("/pages/{name}/{filename}")
def case_page(name: str, filename: str) -> FileResponse:
    folder = _case_dir(name)
    if folder is None:
        raise HTTPException(404, name)
    # Rendered invoice pages sit in _pages; loss photos sit beside the documents.
    for candidate in (folder / "_pages" / filename, folder / filename):
        path = candidate.resolve()
        if path.is_file() and folder.resolve() in path.parents:
            return FileResponse(path)
    raise HTTPException(404, filename)


@app.get("/api/price")
def price(
    median: float = 300.0,
    sigma: float = 0.35,
    p_covered: float = 1.0,
    limit_bias: float = -0.05,
    limit_sigma: float = 0.3,
    spread: float = pricing.DEFAULT_SPREAD,
) -> dict:
    """Live charge and limit for one belief, plus the curves the Pricing view draws."""
    est = Estimate(position=1, p_covered=p_covered, median=median, sigma=sigma)
    opp = Opponents(limit_bias=limit_bias, limit_sigma=limit_sigma)
    a = pricing.charge(est, opp)
    b = pricing.limit(est, spread, own_charge=a)
    grid = np.linspace(max(median * 0.15, 1e-6), median * 2.6, 160)
    log_grid = np.log(grid)
    mu = np.log(median)
    density = norm.pdf(log_grid, mu, sigma) / grid
    survival = p_covered * norm.sf(log_grid, mu, sigma)
    # Expected income of charging a: paid outright when a <= t, else only if the reviewer allows it.
    q = (np.arange(200) + 0.5) / 200
    log_t = mu + sigma * norm.ppf(q)
    excess = log_grid[:, None] - log_t[None, :]
    p_paid = np.where(excess <= 0, 1.0, norm.sf(excess, loc=limit_bias, scale=limit_sigma))
    income = p_covered * grid * p_paid.mean(axis=1)
    return {
        "a": a,
        "b": b,
        "p10": round(float(np.exp(mu + sigma * norm.ppf(0.1))), 2),
        "p90": round(float(np.exp(mu + sigma * norm.ppf(0.9))), 2),
        "reject_below": pricing.REJECT_BELOW,
        "uncovered_charge": pricing.UNCOVERED_CHARGE,
        "covered": p_covered >= pricing.CHARGE_MIN_P_COVERED,
        "grid": [round(float(x), 2) for x in grid],
        "density": [float(x) for x in density / density.max()],
        "survival": [float(x) for x in survival],
        "income": [float(x) for x in income / max(income.max(), 1e-9)],
    }


app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
