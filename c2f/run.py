"""CLI for the live game.

  uv run python -m c2f.run case <game_id> [--dry]       key, decrypt, extract, assess, price, submit
  uv run python -m c2f.run sample <dir>                  local case directory, no API, no submit
  uv run python -m c2f.run play [--from <game_id>]      loop: wait for each game start, then run it
  uv run python -m c2f.run override <game_id> <pos> <a> <b>   resubmit one item, rest unchanged

Every run appends a record to out/runs.jsonl (tokens, seconds, estimates, submission). In
play mode every scored game is evaluated against the leaderboard (c2f.review) while waiting
for the next one, appended to out/games.jsonl, and feeds the calibration of the next run.
"""

import argparse
import json
import os
import time
from datetime import UTC, datetime
from pathlib import Path

import requests

from c2f import (
    api,
    calibrate,
    eval_ingest,
    history,
    llm,
    plugins,
    provenance,
    review,
    scoreboard,
    ui,
)
from c2f import assess as assess_mod
from c2f import case as case_io
from c2f.assess import assess
from c2f.extract import extract
from c2f.models import LineItem, Submission
from c2f.pricing import (
    CHARGE_MIN_P_COVERED,
    COVERED_CHARGE_MULT,
    FLOOR_CHARGE,
    REJECT_BELOW,
    UNCOVERED_CHARGE_MULT,
    VALUABLES_LIMIT_MULT,
    decide,
)

CASES = Path("cases/[PUBLIC] EHL Cases/cases")
OUT = Path("out")
RUNS = OUT / "runs.jsonl"
KEY_TIMEOUT_SECONDS = 45
# Kept clear for decrypt, parse, LLM, price and submit (AGENTS.md: well under 20s, on a 60s
# window). Off-clock work before a case release must finish this far ahead of it.
CASE_WINDOW_SECONDS = 60


say = ui.say


class Clock:
    """Tracks elapsed time since start and since the last step, for step-by-step logs."""

    def __init__(self) -> None:
        self.t0 = self.last = time.perf_counter()

    def step(self, msg: str) -> None:
        now = time.perf_counter()
        ui.step(msg, now - self.last, now - self.t0)
        self.last = now


def provisional_submission(items: list[LineItem]) -> list[Submission]:
    """A free-upside issuer baseline that preserves exact invoice position identifiers.

    Sent before the assessment, so a failure between here and the final submission costs the
    difference rather than everything. Game 11 lost 36017 EUR, forty times our net at the time,
    because 22 items went in at 0/0.
    """
    return [Submission(position=i.position, charge=FLOOR_CHARGE, limit=0.0) for i in items]


def run_case(game_id: int, dry: bool, local_dir: Path | None = None) -> None:
    llm.drain_calls()  # failed runs must not leak call records into the next game
    clock = Clock()
    case_id = local_dir.name if local_dir else f"case_{game_id:02d}"
    ui.rule(f"GAME {game_id}  {case_id}" + ("  DRY RUN" if dry else ""), ui.BOLD + ui.BLUE)
    if local_dir is None:
        key = wait_for_key(game_id)
        clock.step("got decryption key")
        local_dir = case_io.decrypt(CASES / f"{case_id}.zip", key, OUT / case_id / "files")
        clock.step(f"decrypted to {local_dir}")
    case = case_io.load(local_dir, case_id)
    clock.step(f"loaded case: {len(case.image_paths)} images, {len(case.invoice_text)} chars")
    (OUT / case_id).mkdir(parents=True, exist_ok=True)
    submission_path = OUT / case_id / "submission.json"
    receipt_path = OUT / case_id / "submission-receipt.json"
    items = extract(case)
    clock.step(f"extracted {len(items)} line items")
    provisional = provisional_submission(items)
    provisional_response = None
    if not dry and not receipt_path.exists():
        provisional_response = api.submit(game_id, provisional)
        clock.step("submitted provisional baseline")
    say("assessing with LLM (racing models) ...")
    estimates = assess(case, items)
    clock.step("assessed " + " ".join(f"{c['model']}" for c in llm.calls if c["label"] == "assess"))
    cal = calibrate.calibration()
    by_pos = {i.position: i for i in items}
    priced = [cal.apply(e, by_pos.get(e.position)) for e in estimates]
    clock.step("calibrated")
    ui.kv(cal.as_dict())
    subs = decide(priced, cal.spread)
    subs, plugin_report = plugins.apply(subs, priced)
    if plugin_report["enabled"]:
        ui.kv({"plugins": plugin_report})
    submission_path.write_text(json.dumps([s.model_dump() for s in subs]))
    clock.step(f"priced, wrote {submission_path}")
    ui.rule("PRICING", ui.BOLD)
    ui.pricing_table(items, priced, subs)
    ui.rule("REASONING", ui.DIM)
    ui.reasoning(priced)
    print()
    if dry:
        response = None
        say("dry run: not submitting", ui.YELLOW)
    else:
        say("submitting ...")
        response = api.submit(game_id, subs)
        receipt_path.write_text(json.dumps(response))
        clock.step(f"submitted: {response}")
        try:
            eval_ingest.record_submission(game_id, items, priced, subs)
        except Exception as e:  # the submission itself already succeeded; never fail on this
            say(f"eval logging failed (submission itself succeeded): {e!r}")
    record = {
        "time": datetime.now(UTC).isoformat(timespec="seconds"),
        "game_id": game_id,
        "dry": dry,
        "seconds_total": round(time.perf_counter() - clock.t0, 2),
        "llm_calls": llm.drain_calls(),
        "calibration": cal.as_dict(),
        "case_stats": {
            "policy_chars": len(case.policy),
            "description_chars": len(case.description),
            "invoice_pages": sum("_pages" in p for p in case.image_paths),
            "photos": sum("_pages" not in p for p in case.image_paths),
            "items_without_quantity": sum(i.quantity == 0 for i in items),
        },
        "invoice_text": case.invoice_text,
        "items": [i.model_dump() for i in items],
        "assessment_raw": list(assess_mod.last_raw),
        "estimates": [e.model_dump() for e in estimates],
        "priced": [e.model_dump() for e in priced],
        "submission": [s.model_dump() for s in subs],
        "plugins": plugin_report,
        "provisional_submission": [s.model_dump() for s in provisional],
        "provisional_response": provisional_response,
        "submit_response": response,
        "provenance": provenance.capture(
            text_inputs={"assessment_prompt": assess_mod.INSTRUCTIONS},
            file_inputs={"price_table": assess_mod.PRICES},
            config={
                "team": os.environ.get("C2F_TEAM"),
                "primary_model": llm.MODEL,
                "fallback_model": llm.FALLBACK,
                "gemini_runs": assess_mod.GEMINI_RUNS,
                "luna_model": assess_mod.LUNA_MODEL,
                "luna_runs": assess_mod.LUNA_RUNS,
                "luna_effort": assess_mod.LUNA_EFFORT,
                "assessment_deadline_seconds": assess_mod.DEADLINE,
                "plugins": sorted(plugins.enabled()),
                "pricing": {
                    "charge_min_p_covered": CHARGE_MIN_P_COVERED,
                    "reject_below": REJECT_BELOW,
                    "covered_charge_mult": COVERED_CHARGE_MULT,
                    "uncovered_charge_mult": UNCOVERED_CHARGE_MULT,
                    "valuables_limit_mult": VALUABLES_LIMIT_MULT,
                    "floor_charge": FLOOR_CHARGE,
                },
            },
            history=history.snapshot(),
        ),
    }
    log(record)
    tokens = sum((c["input_tokens"] or 0) + (c["output_tokens"] or 0) for c in record["llm_calls"])
    total_a = sum(s.charge for s in subs)
    say(f"game {game_id} done", ui.BOLD + ui.GREEN)
    ui.kv(
        {
            "seconds": record["seconds_total"],
            "tokens": tokens,
            "items": len(subs),
            "charge": f"{total_a:.2f} EUR",
            "submitted": not dry,
        }
    )
    ui.note(f"logged to {RUNS}", ui.GREY)


def wait_for_key(game_id: int) -> str:
    """The key endpoint answers 403 until start_time; poll it."""
    say(f"polling key for game {game_id} ...")
    attempts = 0
    deadline = time.monotonic() + KEY_TIMEOUT_SECONDS
    while True:
        try:
            return api.decryption_key(game_id)
        except requests.HTTPError as e:
            if e.response.status_code != 403:
                raise
            if time.monotonic() >= deadline:
                raise TimeoutError(
                    f"game {game_id} key unavailable after {KEY_TIMEOUT_SECONDS}s"
                ) from e
            attempts += 1
            if attempts % 10 == 0:
                say(f"still 403 after {attempts} polls, game not started yet")
            time.sleep(1)


def review_finished() -> None:
    """Evaluate every scored game not yet in out/games.jsonl (a game is scored once the
    next one starts, so this catches the previous game while we wait for the next)."""
    team = os.environ.get("C2F_TEAM")
    if not team:
        return
    done = review.reviewed_games()
    for g in api.leaderboard_games():
        if g["status"] == "completed" and g["id"] not in done:
            try:
                record = review.log_review(g["id"], team)
                eval_ingest.summarize_pricing(record)
            except Exception as e:
                say(f"review of game {g['id']} failed: {e!r}", ui.YELLOW)


def post_game_digest(budget: float) -> None:
    """Print where the money went and what our acceptance limit cost, after a game is scored.

    Off-clock only: it refetches every completed game and sweeps a grid over every reviewed
    item, both of which grow with every game played. Never fatal, never called once the next
    case release is close, and handed a hard `budget` in seconds so a slow endpoint stops it
    early instead of eating into the submission window.
    """
    try:
        scoreboard.main(deadline=time.monotonic() + budget)
    except Exception as e:
        say(f"scoreboard failed: {e!r}", ui.YELLOW)


def countdown(seconds: float, label: str) -> None:
    """Sleep until the deadline, printing the remaining time at sensible intervals."""
    deadline = time.monotonic() + seconds
    while (left := deadline - time.monotonic()) > 0:
        if left > 600:
            left_str, nap = f"{left / 60:.0f} min", 300
        elif left > 60:
            left_str, nap = f"{left / 60:.1f} min", 60
        elif left > 10:
            left_str, nap = f"{left:.0f}s", 10
        else:
            left_str, nap = f"{left:.0f}s", 1
        say(f"{label} in {left_str}", ui.GREY if left > 60 else ui.BOLD)
        time.sleep(min(nap, left))


def play(start_from: int) -> None:
    ui.rule("PLAY", ui.BOLD + ui.MAGENTA)
    say("fetching game list ...")
    games = {g["id"]: datetime.fromisoformat(g["start_time"]) for g in api.games()}
    todo = [g for g in sorted(games) if g >= start_from]
    say(f"{len(games)} games listed, {ui.paint(str(len(todo)), ui.BOLD)} from game {start_from} on")
    if os.environ.get("C2F_TEAM"):
        say(f"opponent fit enabled for team {os.environ['C2F_TEAM']!r}", ui.GREEN)
    else:
        say("C2F_TEAM not set: using default opponent model", ui.YELLOW)
    done, failed, skipped = [], [], []
    for game_id in todo:
        start = games[game_id]
        wait = (start - datetime.now(UTC)).total_seconds()
        if wait < -600:
            skipped.append(game_id)
            continue  # long over
        if wait > 120:
            review_finished()
            # needs the review above to have landed the new game. CASE_WINDOW stays clear for
            # the pipeline no matter how slow the digest's network work turns out to be.
            left = (start - datetime.now(UTC)).total_seconds()
            if left > 90:
                post_game_digest(left - CASE_WINDOW_SECONDS)
            # Bucket ingestion is deliberately NOT run here: it does unbounded paginated
            # network work (eval_client's per-page timeout is 10s) with no cap, so a backlog
            # could eat into the next game's submission window. Run it off-clock instead:
            # `uv run python -m c2f.eval_ingest`. See c2f/eval_ingest.py's module docstring.
            wait = (start - datetime.now(UTC)).total_seconds()  # off-clock work took real time
        at = start.astimezone().strftime("%H:%M:%S")
        say(f"next: game {game_id} starts {at} (in {wait:.0f}s)", ui.BOLD + ui.BLUE)
        if wait > 0:
            countdown(wait, f"game {game_id}")
        try:
            run_case(game_id, dry=False)
            done.append(game_id)
        except Exception as e:  # keep the loop alive for the next game
            failed.append(game_id)
            say(f"game {game_id} FAILED: {e!r}", ui.BOLD + ui.RED)
            say(f"fix manually: uv run python -m c2f.run case {game_id}", ui.YELLOW)
            log(
                {
                    "time": datetime.now(UTC).isoformat(),
                    "game_id": game_id,
                    "error": repr(e),
                    "llm_calls": llm.drain_calls(),
                }
            )
        session(done, failed, skipped, "session so far")
    session(done, failed, skipped, "no more games")


def session(done: list[int], failed: list[int], skipped: list[int], label: str) -> None:
    say(
        f"{label}: {ui.paint(f'{len(done)} done', ui.GREEN)}"
        f"  {ui.paint(f'{len(failed)} failed', ui.RED if failed else ui.GREY)}"
        f"  {ui.paint(f'{len(skipped)} skipped', ui.GREY)}"
    )
    if failed:
        ui.note(f"failed: {failed}", ui.RED)


def override(game_id: int, position: int, charge: float, limit: float) -> None:
    path = OUT / f"case_{game_id:02d}" / "submission.json"
    subs = [Submission(**s) for s in json.loads(path.read_text())]
    for s in subs:
        if s.position == position:
            s.charge, s.limit = charge, limit
    path.write_text(json.dumps([s.model_dump() for s in subs]))
    response = api.submit(game_id, subs)
    log(
        {
            "time": datetime.now(UTC).isoformat(timespec="seconds"),
            "game_id": game_id,
            "override": {"position": position, "charge": charge, "limit": limit},
            "submission": [s.model_dump() for s in subs],
            "submit_response": response,
        }
    )
    say(f"override game {game_id} pos {position} -> a={charge} b={limit}: {response}", ui.GREEN)


def log(record: dict) -> None:
    OUT.mkdir(exist_ok=True)
    with RUNS.open("a") as f:
        f.write(json.dumps(record) + "\n")


def main() -> None:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("case")
    c.add_argument("game_id", type=int)
    c.add_argument("--dry", action="store_true")
    sm = sub.add_parser("sample")
    sm.add_argument("dir", type=Path)
    pl = sub.add_parser("play")
    pl.add_argument("--from", dest="start_from", type=int, default=1)
    o = sub.add_parser("override")
    o.add_argument("game_id", type=int)
    o.add_argument("position", type=int)
    o.add_argument("charge", type=float)
    o.add_argument("limit", type=float)
    args = p.parse_args()
    if args.cmd == "case":
        run_case(args.game_id, args.dry)
    elif args.cmd == "sample":
        run_case(0, dry=True, local_dir=args.dir)
    elif args.cmd == "play":
        play(args.start_from)
    else:
        override(args.game_id, args.position, args.charge, args.limit)


if __name__ == "__main__":
    main()
