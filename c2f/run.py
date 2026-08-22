"""CLI for the live game.

  uv run python -m c2f.run case <game_id> [--dry]       key, decrypt, extract, assess, price, submit
  uv run python -m c2f.run sample <dir>                  local case directory, no API, no submit
  uv run python -m c2f.run play [--from <game_id>]      loop: wait for each game start, then run it
  uv run python -m c2f.run override <game_id> <pos> <a> <b>   resubmit one item, rest unchanged

Every run appends a record to out/runs.jsonl (tokens, seconds, estimates, submission).
"""

import argparse
import json
import os
import time
from datetime import UTC, datetime
from pathlib import Path

import requests

from c2f import api, fit, llm
from c2f import case as case_io
from c2f.assess import assess
from c2f.extract import extract
from c2f.models import Opponents, Submission
from c2f.pricing import decide

CASES = Path("cases/[PUBLIC] EHL Cases/cases")
OUT = Path("out")
RUNS = OUT / "runs.jsonl"


def run_case(game_id: int, dry: bool, local_dir: Path | None = None) -> None:
    t0 = time.perf_counter()
    case_id = local_dir.name if local_dir else f"case_{game_id:02d}"
    if local_dir is None:
        key = wait_for_key(game_id)
        local_dir = case_io.decrypt(CASES / f"{case_id}.zip", key, OUT / case_id / "files")
    case = case_io.load(local_dir, case_id)
    (OUT / case_id).mkdir(parents=True, exist_ok=True)
    items = extract(case)
    estimates = assess(case, items)
    opp = opponents(game_id)
    subs = decide(estimates, opp)
    (OUT / case_id / "submission.json").write_text(json.dumps([s.model_dump() for s in subs]))
    print_table(items, estimates, subs)
    response = None if dry else api.submit(game_id, subs)
    record = {
        "time": datetime.now(UTC).isoformat(timespec="seconds"),
        "game_id": game_id,
        "dry": dry,
        "seconds_total": round(time.perf_counter() - t0, 2),
        "llm_calls": llm.drain_calls(),
        "opponents": opp.model_dump(),
        "items": [i.model_dump() for i in items],
        "estimates": [e.model_dump() for e in estimates],
        "submission": [s.model_dump() for s in subs],
        "submit_response": response,
    }
    log(record)
    tokens = sum((c["input_tokens"] or 0) + (c["output_tokens"] or 0) for c in record["llm_calls"])
    print(f"game {game_id}: {record['seconds_total']}s, {tokens} tokens, submitted={not dry}")


def opponents(game_id: int) -> Opponents:
    """Fit from finished games if we know our team name on the leaderboard, else defaults."""
    team = os.environ.get("C2F_TEAM")
    if not team:
        return Opponents()
    try:
        return fit.fit(team, list(range(1, game_id)))
    except Exception as e:
        print(f"opponent fit failed: {e!r}")
        return Opponents()


def wait_for_key(game_id: int) -> str:
    """The key endpoint answers 403 until start_time; poll it."""
    while True:
        try:
            return api.decryption_key(game_id)
        except requests.HTTPError as e:
            if e.response.status_code != 403:
                raise
            time.sleep(1)


def play(start_from: int) -> None:
    games = {g["id"]: datetime.fromisoformat(g["start_time"]) for g in api.games()}
    for game_id in sorted(g for g in games if g >= start_from):
        start = games[game_id]
        wait = (start - datetime.now(UTC)).total_seconds()
        if wait < -600:
            continue  # long over
        print(f"game {game_id} starts {start.isoformat()} (in {wait:.0f}s)")
        if wait > 0:
            time.sleep(wait)
        try:
            run_case(game_id, dry=False)
        except Exception as e:  # keep the loop alive for the next game
            print(f"game {game_id} failed: {e!r}")
            log({"time": datetime.now(UTC).isoformat(), "game_id": game_id, "error": repr(e)})


def print_table(items, estimates, subs) -> None:
    print(
        f"{'pos':>3} {'qty':>7} {'unit':<5} {'p_cov':>5} {'median':>8} {'sig':>4} {'a':>8} {'b':>8}"
    )
    for i, e, s in zip(items, estimates, subs, strict=True):
        print(
            f"{i.position:>3} {i.quantity:>7.2f} {i.unit:<5} {e.p_covered:>5.2f} {e.median:>8.0f}"
            f" {e.sigma:>4.2f} {s.charge:>8.2f} {s.limit:>8.2f}  {i.description[:50]}"
        )
    for e in estimates:
        print(f"  {e.position}: {e.reasoning[:200]}")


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
    print("submit:", response)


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
