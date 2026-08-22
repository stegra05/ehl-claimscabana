"""CLI: run a case end to end, auto-submit, and let a human override single items.

uv run python -m c2f.run case <dir-or-zip> [--dry]
    decrypt if needed, extract, assess, price, submit; appends a record to out/runs.jsonl
uv run python -m c2f.run override <case_id> <pos> <a> <b>
    resubmit one item, rest unchanged
"""

import argparse
import json
import time
from datetime import UTC, datetime
from pathlib import Path

from c2f import api, llm
from c2f import case as case_io
from c2f.assess import assess
from c2f.extract import extract
from c2f.models import Opponents, Submission
from c2f.pricing import decide

OUT = Path("out")
RUNS = OUT / "runs.jsonl"


def run_case(source: Path, dry: bool) -> None:
    t0 = time.perf_counter()
    case_id = source.stem
    if source.suffix == ".zip":
        key = api.decryption_key(case_id)
        source = case_io.decrypt(source, key, OUT / case_id / "files")
    case = case_io.load(source, case_id)
    items = extract(case)
    estimates = assess(case, items)
    opp = Opponents()
    subs = decide(estimates, opp)
    out = OUT / case_id
    out.mkdir(parents=True, exist_ok=True)
    (out / "submission.json").write_text(json.dumps([s.model_dump() for s in subs], indent=1))
    print_table(items, estimates, subs)
    response = None if dry else api.submit(case_id, subs)
    record = {
        "time": datetime.now(UTC).isoformat(timespec="seconds"),
        "case_id": case_id,
        "dry": dry,
        "seconds_total": round(time.perf_counter() - t0, 2),
        "llm_calls": llm.drain_calls(),
        "opponents": opp.model_dump(),
        "items": [i.model_dump() for i in items],
        "estimates": [e.model_dump() for e in estimates],
        "submission": [s.model_dump() for s in subs],
        "submit_response": response,
    }
    with RUNS.open("a") as f:
        f.write(json.dumps(record) + "\n")
    tokens = sum((c["input_tokens"] or 0) + (c["output_tokens"] or 0) for c in record["llm_calls"])
    print(f"total {record['seconds_total']}s, {tokens} tokens, submit: {response}")


def print_table(items, estimates, subs) -> None:
    print(
        f"{'pos':>3} {'qty':>7} {'unit':<5} {'p_cov':>5} {'median':>8} {'sig':>4} {'a':>8} {'b':>8}"
    )
    for i, e, s in zip(items, estimates, subs, strict=True):
        print(
            f"{i.position:>3} {i.quantity:>7.2f} {i.unit:<5} {e.p_covered:>5.2f} {e.median:>8.0f}"
            f" {e.sigma:>4.2f} {s.charge:>8.2f} {s.limit:>8.2f}  {i.description[:50]}"
        )


def override(case_id: str, position: int, charge: float, limit: float) -> None:
    path = OUT / case_id / "submission.json"
    subs = [Submission(**s) for s in json.loads(path.read_text())]
    for s in subs:
        if s.position == position:
            s.charge, s.limit = charge, limit
    path.write_text(json.dumps([s.model_dump() for s in subs], indent=1))
    response = api.submit(case_id, subs)
    with RUNS.open("a") as f:
        f.write(
            json.dumps(
                {
                    "time": datetime.now(UTC).isoformat(timespec="seconds"),
                    "case_id": case_id,
                    "override": {"position": position, "charge": charge, "limit": limit},
                    "submission": [s.model_dump() for s in subs],
                    "submit_response": response,
                }
            )
            + "\n"
        )
    print("submit:", response)


def main() -> None:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("case")
    c.add_argument("source", type=Path)
    c.add_argument("--dry", action="store_true")
    o = sub.add_parser("override")
    o.add_argument("case_id")
    o.add_argument("position", type=int)
    o.add_argument("charge", type=float)
    o.add_argument("limit", type=float)
    args = p.parse_args()
    if args.cmd == "case":
        run_case(args.source, args.dry)
    else:
        override(args.case_id, args.position, args.charge, args.limit)


if __name__ == "__main__":
    main()
