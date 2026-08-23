"""Pitch dashboard: serves web/ and proxies the public leaderboard API.

The leaderboard sends no CORS headers, so the browser cannot call it directly. Everything
the page needs goes through this app on one origin. Run with:

    uv run uvicorn c2f.web:app --port 8000
"""

import base64
import binascii
import json
import os
import queue
import re
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import numpy as np
import pymupdf
import requests
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from scipy.stats import norm

from c2f import assess as assess_io
from c2f import calibrate, llm, pricing, recall
from c2f import case as case_io
from c2f.assess import assess
from c2f.extract import extract
from c2f.models import Case, Estimate, LineItem

# Our name on the leaderboard. The team-scoped feeds 404 on a name the tournament does not
# know, which blanks the dashboard, so it follows C2F_TEAM like the rest of the package.
TEAM = os.environ.get("C2F_TEAM", "Codacabana")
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
UPLOADS = OUT / "uploads"
NO_KEY = "No model key on this machine. Set GEMINI_API_KEY or OPEN_AI_API_KEY in .env."
# One upload is a policy, a description, an invoice PDF and a photo. Nothing legitimate is bigger.
MAX_UPLOAD = 20 * 1024 * 1024
# Upstream sets cache-control: max-age=5, so there is nothing to gain from polling faster.
TTL = 5.0
# Endpoints the page is allowed to reach, and whether they are scoped to our team.
FEEDS = {
    "standings": {},
    "performance": {"team": TEAM},
    "matrix": {},
    "matchup": {"team": TEAM},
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
    return bool(os.environ.get("GEMINI_API_KEY") or llm.openai_key())


def _case_dir(name: str) -> Path | None:
    """Where a case's documents live: the folder c2f.run decrypted into, the shared cases folder,
    or the staging folder of a file upload. Returns None when we hold no documents for it."""
    if match := re.fullmatch(r"upload_([0-9a-f]{12})", name):
        folder = UPLOADS / match.group(1)
        return folder if folder.is_dir() else None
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
        raise HTTPException(503, NO_KEY)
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
    by_pos = {i.position: i for i in items}
    priced = [cal.apply(e, by_pos.get(e.position)) for e in estimates]
    subs = pricing.decide(priced, cal.spread)
    mark("charge and limit priced")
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
    a = pricing.charge(est)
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


# ---------------------------------------------------------------------- live pipeline


class RunRequest(BaseModel):
    """The four documents a case is made of, as uploaded by the browser."""

    policy: str
    description: str
    invoice_pdf: str  # base64
    image: str | None = None  # base64
    image_name: str = "photo.png"


@app.post("/api/pipeline/run")
def pipeline_run(req: RunRequest) -> StreamingResponse:
    """Run the real pipeline on uploaded documents, one JSON event per node as it happens.

    The page draws the pipeline as a graph, so it needs to know when each step starts and what
    it produced, not only the final answer. Newline delimited JSON over the one POST: an upload
    cannot use EventSource, and a run id plus a second GET would be server state for nothing.
    """
    if not _can_run():
        raise HTTPException(503, NO_KEY)
    name, folder = _stage(req)
    return StreamingResponse(_events(name, folder), media_type="application/x-ndjson")


def _stage(req: RunRequest) -> tuple[str, Path]:
    """Write the upload to out/uploads/<token> in the layout case_io.load expects."""
    suffix = Path(req.image_name).suffix.lower()
    if req.image and suffix not in case_io.IMAGE_SUFFIXES:
        raise HTTPException(400, f"{suffix or 'that file'} is not an image we can read")
    token = uuid.uuid4().hex[:12]
    folder = UPLOADS / token
    folder.mkdir(parents=True, exist_ok=True)
    _prune()
    (folder / "policy.txt").write_text(req.policy)
    (folder / "description.txt").write_text(req.description)
    (folder / "invoices.pdf").write_bytes(_decode(req.invoice_pdf, "invoice"))
    if req.image:
        (folder / f"photo{suffix}").write_bytes(_decode(req.image, "photo"))
    return f"upload_{token}", folder


def _prune(keep: int = 20) -> None:
    """A pitch runs the same case over and over, and every run keeps a photo. Hold the last few."""
    folders = sorted(UPLOADS.iterdir(), key=lambda f: f.stat().st_mtime, reverse=True)
    for old in folders[keep:]:
        for path in sorted(old.rglob("*"), reverse=True):
            path.unlink() if path.is_file() else path.rmdir()
        old.rmdir()


def _decode(payload: str, what: str) -> bytes:
    try:
        raw = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError) as e:
        raise HTTPException(400, f"the {what} is not valid base64") from e
    if not raw or len(raw) > MAX_UPLOAD:
        raise HTTPException(400, f"the {what} is empty or over {MAX_UPLOAD // 2**20} MB")
    return raw


def _events(name: str, folder: Path) -> Iterator[str]:
    """Drive the pipeline on a worker thread and hand every event straight to the browser."""
    q: queue.Queue = queue.Queue()

    def emit(node: str, status: str, **fields: Any) -> None:
        q.put({"node": node, "status": status, **fields})

    def work() -> None:
        try:
            _pipeline(name, folder, emit)
        except Exception as e:
            # A failure is part of the picture: the page paints it on the node that broke.
            emit("*", "error", message=_short(e))
        finally:
            q.put(None)

    threading.Thread(target=work, daemon=True).start()
    while (event := q.get()) is not None:
        yield json.dumps(event) + "\n"


def _short(e: Exception) -> str:
    """A message fit for a node caption: no absolute paths, no essay."""
    return f"{type(e).__name__}: {e}".replace(f"{ROOT}/", "")[:180]


Emit = Callable[..., None]


def _desc(by_pos: dict[int, LineItem], position: int) -> str:
    item = by_pos.get(position)
    return item.description if item else ""


def _pipeline(name: str, folder: Path, emit: Emit) -> None:
    """The same steps in the same order as c2f.run.run_case, reported node by node."""
    llm.drain_calls()
    t0 = time.perf_counter()

    def done(node: str, started: float, summary: str, detail: Any = None) -> None:
        emit(
            node,
            "done",
            seconds=round(time.perf_counter() - started, 2),
            summary=summary,
            detail=detail,
        )

    photo = next((f for f in folder.iterdir() if f.suffix.lower() in case_io.IMAGE_SUFFIXES), None)
    emit("policy", "done", summary="Policy conditions loaded")
    emit("description", "done", summary="Loss report loaded")
    emit("invoice", "done", summary="Invoice report loaded")
    if photo:
        emit("photo", "done", summary="Photo loaded")
    else:
        emit("photo", "skipped", summary="No photo loaded")

    started = time.perf_counter()
    emit("load", "running")
    case = case_io.load(folder, name)
    pages = [p for p in case.image_paths if "_pages" in p]
    photos = [p for p in case.image_paths if "_pages" not in p]
    url = f"/pages/{name}/"
    done(
        "load",
        started,
        f"{len(pages)} invoice page{'s' if len(pages) != 1 else ''}",
        {
            "policy_chars": len(case.policy),
            "description_chars": len(case.description),
            "invoice_chars": len(case.invoice_text),
            "pages": [url + Path(p).name for p in pages],
            "photos": [url + Path(p).name for p in photos],
            "description": case.description,
        },
    )

    # The prompt context and the calibration do not depend on the invoice, so they are read
    # while the table parser works. The one that matters is the assessment fan out below.
    with ThreadPoolExecutor(2) as pool:
        context = pool.submit(_context, emit)
        items = _extract(case, emit)
    lessons, cal, counts = context.result()
    # Verdicts on lines that look like these ones, attached to the line they are about. It needs
    # the extracted items, so it is built here rather than in _context.
    extra = recall.block(items) + lessons

    # One prompt is built from all four sources and sent to every voice, so the graph shows it once.
    emit(
        "prompt",
        "done",
        summary=f"{len(items)} line items, {counts['verdicts']} verdicts",
        detail={
            "policy_chars": len(case.policy),
            "description_chars": len(case.description),
            "items": len(items),
            "price_rows": counts["rows"],
            "verdicts": counts["verdicts"],
            "copies": assess_io.GEMINI_RUNS,
        },
    )
    runs = _assessments(case, items, extra, emit)

    started = time.perf_counter()
    emit("aggregate", "running")
    ests = assess_io.aggregate(runs)
    done(
        "aggregate",
        started,
        f"{len(runs)} runs combined",
        {"items": [e.model_dump() for e in ests]},
    )

    started = time.perf_counter()
    emit("caps", "running")
    flagged = {p: f for p, f in assess_io.flags(items).items() if f}
    capped = assess_io.apply_caps(items, ests)
    hard = [p for p, f in flagged.items() if assess_io.HARD_CAP_FLAGS.intersection(f)]
    done(
        "caps",
        started,
        f"{len(flagged)} item{'s' if len(flagged) != 1 else ''} flagged, {len(hard)} capped",
        {
            "flags": {str(p): f for p, f in flagged.items()},
            "hard": hard,
            "items": [e.model_dump() for e in capped],
        },
    )

    started = time.perf_counter()
    emit("calibrate", "running")
    by_pos = {i.position: i for i in items}
    priced = [cal.apply(e, by_pos.get(e.position)) for e in capped]
    raised = sum(
        1 for before, after in zip(capped, priced, strict=True) if after.sigma > before.sigma
    )
    done(
        "calibrate",
        started,
        f"{raised} sigmas floored",
        {
            "shifts": cal.as_dict(),
            "items": [
                {**after.model_dump(), "median_before": before.median, "sigma_before": before.sigma}
                for before, after in zip(capped, priced, strict=True)
            ],
        },
    )

    started = time.perf_counter()
    emit("price", "running")
    subs = pricing.decide(priced, cal.spread)
    charged, accepted = sum(s.charge for s in subs), sum(s.limit for s in subs)
    done(
        "price",
        started,
        f"{charged:,.0f} EUR charged, {accepted:,.0f} EUR accepted",
        {
            "spread": round(cal.spread, 3),
            "reject_below": pricing.REJECT_BELOW,
            "items": [
                {
                    "position": s.position,
                    "description": _desc(by_pos, s.position),
                    "charge": s.charge,
                    "limit": s.limit,
                    "median": e.median,
                    "sigma": e.sigma,
                    "p_covered": e.p_covered,
                    "stated_value": e.stated_value,
                    "reasoning": e.reasoning,
                }
                for s, e in zip(subs, priced, strict=True)
            ],
        },
    )

    emit(
        "submission",
        "done",
        summary=f"{len(subs)} positions, ready to PUT",
        detail={"submission": [s.model_dump() for s in subs], "sent": False},
    )
    calls = llm.drain_calls()
    emit(
        "*",
        "finished",
        seconds_total=round(time.perf_counter() - t0, 2),
        tokens=sum((c["input_tokens"] or 0) + (c["output_tokens"] or 0) for c in calls),
        calls=len(calls),
    )


def _context(emit: Emit) -> tuple[str, calibrate.Calibration, dict]:
    """Market prices, past verdicts and the calibration: everything not read off this case."""
    started = time.perf_counter()
    emit("prices", "running")
    rows = assess_io.price_ranges().splitlines()[1:]
    trades = sorted({r.split(",")[0] for r in rows if r})
    emit(
        "prices",
        "done",
        seconds=round(time.perf_counter() - started, 2),
        summary=f"{len(rows)} market rows over {len(trades)} trades",
        detail={"trades": trades, "rows": rows},
    )

    started = time.perf_counter()
    emit("lessons", "running")
    lines = [ln for ln in assess_io.lessons().splitlines() if ln]
    extra = assess_io.lessons_block()
    emit(
        "lessons",
        "done",
        seconds=round(time.perf_counter() - started, 2),
        summary=f"{len(lines)} verdicts recalled from reviewed cases",
        detail={"lines": lines},
    )

    started = time.perf_counter()
    emit("calibration", "running")
    cal = calibrate.calibration()
    emit(
        "calibration",
        "done",
        seconds=round(time.perf_counter() - started, 2),
        summary=f"spread {cal.spread:.2f}, sigma floor {cal.sigma_floor:.2f}",
        detail=cal.as_dict(),
    )
    return extra, cal, {"rows": len(rows), "verdicts": len(lines)}


def _extract(case: Case, emit: Emit) -> list[LineItem]:
    started = time.perf_counter()
    emit("extract", "running")
    before = len(llm.calls)
    items = extract(case)
    # extract() only calls the model when the deterministic table parser gives up.
    fallback = len(llm.calls) > before
    how = "read by the model" if fallback else "extracted"
    emit(
        "extract",
        "done",
        seconds=round(time.perf_counter() - started, 2),
        summary=f"{len(items)} line items {how}",
        detail={"fallback": fallback, "items": [i.model_dump() for i in items]},
    )
    return items


def _assessments(case: Case, items: list[LineItem], extra: str, emit: Emit) -> list[list]:
    """The one step that really runs in parallel: three identical prompts, three nodes.

    The graph draws one node per voice, so the demo runs the three Gemini prompts of
    c2f.assess.voices and leaves out its fourth, Luna. The live pipeline in c2f/run.py is the
    one that submits, and it still runs all four.
    """
    for i in range(1, assess_io.GEMINI_RUNS + 1):
        emit(f"assess-{i}", "running", summary=f"{llm.active_model()}, one prompt of the ensemble")

    def once() -> tuple[list, float]:
        started = time.perf_counter()
        run = assess_io.assess_once(case, items, extra=extra)
        return run, round(time.perf_counter() - started, 2)

    # No context manager: shutdown must not wait on a voice that missed the deadline.
    pool = ThreadPoolExecutor(assess_io.GEMINI_RUNS)
    futures = {pool.submit(once): i for i in range(1, assess_io.GEMINI_RUNS + 1)}
    pool.shutdown(wait=False)
    runs, claimed = [], 0
    try:
        for future in as_completed(futures, timeout=assess_io.DEADLINE):
            node = f"assess-{futures[future]}"
            try:
                run, seconds = future.result()
            except Exception as e:
                emit(node, "error", message=_short(e))
                continue
            runs.append(run)
            # The calls land in llm.calls as they finish, in the same order we see them here.
            made = [c for c in llm.calls if c["label"] == "assess"]
            call = made[claimed] if claimed < len(made) else None
            claimed += 1
            covered = sum(1 for a in run if a.p_covered >= 0.5)
            emit(
                node,
                "done",
                seconds=seconds,
                summary=f"{covered}/{len(run)} covered",
                detail={"call": call, "items": [a.model_dump() for a in run]},
            )
    except TimeoutError:
        for future, i in futures.items():
            if not future.done():
                emit(f"assess-{i}", "error", message=f"dropped after {assess_io.DEADLINE:.0f} s")
    if len(runs) < assess_io.MIN_RUNS:
        raise RuntimeError(f"assessment produced {len(runs)}/{assess_io.GEMINI_RUNS} valid runs")
    return runs


app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
