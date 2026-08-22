"""Off-clock evaluation pipeline (docs/eval_pipeline_handover.md §4): pulls a finished game's
transactions, folds a market-consensus observation into each bucket touched, and leaves state
ready for the submission pipeline to read. Never runs on the 1-minute case clock.

NOT auto-wired into c2f/run.py's play() loop -- only record_submission (below, passive
post-submit logging) runs automatically. ingest_game()/main() are manual
(`uv run python -m c2f.eval_ingest`): the fetch is unbounded paginated network work with no
cap, and play()'s countdown must not gamble the next submission window on it. See
docs/eval_pipeline_handover.md §9 and the `amount`-semantics caveat below.

Bucket mapping: c2f/bucket_estimator.py's ItemStore is written by the submission pipeline at
submit time (see record_submission below) and read back here by (game_id, line_item_index) to
get the bucket_id for each transaction row. If no ItemStore entry exists for an item — we
didn't submit for it, or it predates this wiring — that item's transactions are skipped, not
fabricated a bucket. bucket_id is currently just the LLM-assessed `trade` field (maler,
sanitaer, ...): a coarse stand-in for real feature-extraction-driven bucketing, which is out of
scope here (see handover doc §8).

Scale: a bucket is a trade, so it spans line items orders of magnitude apart (a 40 EUR
touch-up and a 3000 EUR repaint are both `maler`). Nothing absolute is therefore folded into
a bucket -- only the ratio (field amount / our own heuristic median for that same item),
which is scale-free. See c2f/bucket_estimator.py's module docstring for the full argument.
An item recorded without a usable median carries no ratio and is skipped rather than guessed
at.

Each round contributes exactly ONE observation per bucket, computed from that game's rows
only (held in memory here, never re-read from the log). TransactionLog.market_ratios() sees
the whole history and is deliberately not used for this: re-medianing every past round into
what the shrinkage math treats as one fresh, independent data point would double-count
history. That helper is for later analysis and regression, not for the per-round update.

Still not fixed here: `amount` is the real per-reviewer settlement (c2f/review.py's reading,
validated against an exact income reconciliation on real games -- see
docs/eval_pipeline_handover.md §3), so a row where we accepted (accepted=true, amount>0) is
genuinely ambiguous between "fair charge, correctly accepted" and "fraud charge, wrongly
accepted". Capped fraud settlements can therefore still enter the ratio as fair-value signal.
Telling them apart needs every OTHER team's own transactions for that item (what
c2f/review.py already pulls), not just our own team-scoped rows. Do not train or tune from
this estimator's output until that is resolved.

State location: state/eval/ is TRACKED, unlike out/. The bucket correction and the item
mapping are learned across games and are worth sharing between machines: a teammate's clone
can only resolve transactions to buckets if it has the items.csv written at submit time on
the machine that played. Transactions themselves refetch from the API, so only these files
need to travel. out/ stays untracked scratch (decrypted cases, run logs).

Idempotency: ingest_game() checks a persisted set of already-ingested game_ids before doing
anything, so re-running the pipeline never double-counts a game's transactions into the
shrinkage estimate. dry_run mode (fixture replay) deliberately does NOT mark a game ingested:
a rehearsal against saved JSON must not make the real ingest skip that game later.

Scheduling: gate on the leaderboard's own completed status (api.leaderboard_games()) rather
than guessing from timing — a game in progress has incomplete/changing transaction data.
"""

from __future__ import annotations

import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

from c2f import api, eval_client
from c2f.bucket_estimator import BucketStore, ItemStore, TransactionLog, market_ratio
from c2f.models import Estimate, LineItem, Submission

OUT = Path("state/eval")
ITEMS_PATH = OUT / "items.csv"
BUCKETS_PATH = OUT / "buckets.csv"
TXN_LOG_PATH = OUT / "transactions.csv"
INGESTED_PATH = OUT / "ingested_games.json"


def open_stores(
    items_path: Path = ITEMS_PATH,
    buckets_path: Path = BUCKETS_PATH,
    txn_log_path: Path = TXN_LOG_PATH,
) -> tuple[ItemStore, BucketStore, TransactionLog]:
    return (
        ItemStore(items_path),
        BucketStore(buckets_path),
        TransactionLog(txn_log_path, own_team=eval_client.TEAM),
    )


def ingested_games(path: Path = INGESTED_PATH) -> set[int]:
    if not path.exists():
        return set()
    return set(json.loads(path.read_text()))


def mark_ingested(game_id: int, path: Path = INGESTED_PATH) -> None:
    games = ingested_games(path)
    games.add(game_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(sorted(games)))


def record_submission(
    game_id: int,
    items: list[LineItem],
    priced: list[Estimate],
    subs: list[Submission],
    items_path: Path = ITEMS_PATH,
) -> None:
    """Called by the submission pipeline right after a real (non-dry) submit, so this module
    has a bucket_id to resolve each line item against once that game's transactions land, and
    a feature snapshot (item text + our own assessment) for later regression against outcomes.

    Recording our_a/our_b here also unlocks per-item analysis once transactions come back,
    independent of bucket_id: for our own issuer rows, rejected-but-still-paid means our_a was
    fair (<= t), rejected-and-unpaid means our_a was fraud (> t); for our own reviewer rows, a
    reject where we still had to pay (the 1.5x penalty) means our_b sat below the item's real
    t. c2f/review.py already computes the game-level version of this (t_lo/t_hi); this just
    keeps our_a/our_b addressable per item for a finer, later pass.
    """
    by_estimate = {e.position: e for e in priced}
    by_item = {i.position: i for i in items}
    item_store = ItemStore(items_path)
    for s in subs:
        e = by_estimate.get(s.position)
        i = by_item.get(s.position)
        bucket_id = e.trade if e and e.trade else "unknown"
        features = {
            "description": i.description if i else "",
            "quantity": i.quantity if i else None,
            "unit": i.unit if i else "",
            "kind": e.kind if e else "",
            "median": e.median if e else None,
            "sigma": e.sigma if e else None,
            "p_covered": e.p_covered if e else None,
        }
        item_store.record(
            game_id=str(game_id),
            line_item_index=s.position,
            bucket_id=bucket_id,
            our_a=s.charge,
            our_b=s.limit,
            features=features,
        )
    item_store.save()


def ingest_game(
    game_id: int,
    item_store: ItemStore,
    bucket_store: BucketStore,
    txn_log: TransactionLog,
    ingested_path: Path = INGESTED_PATH,
    dry_run: bool = False,
    fixture_dir: Path = eval_client.DEFAULT_FIXTURE_DIR,
) -> dict:
    """Pull one finished game's transactions, tag with bucket_id via ItemStore, log the raw
    rows, and fold one market observation per bucket touched. Idempotent: a game_id already
    in ingested_path is a no-op that returns immediately.

    The observation is the median of (field amount / our own heuristic median) across this
    game's rows for that bucket -- a scale-free ratio, so items of very different size pool
    correctly, and only this game's rows, so history is not re-counted as fresh evidence.
    An item with no recorded median (no features, or median <= 0) yields no ratio and is
    skipped; a bucket with no usable ratio this game is left untouched rather than seeded
    empty.
    """
    if game_id in ingested_games(ingested_path):
        return {"game_id": game_id, "skipped": "already_ingested"}

    rows = eval_client.fetch_transactions(game_id, dry_run=dry_run, fixture_dir=fixture_dir)
    by_item: dict[int, list[dict]] = defaultdict(list)
    for row in rows:
        by_item[row["line_item_index"]].append(row)

    ratios: dict[str, list[float]] = defaultdict(list)
    skipped_items: list[int] = []
    for line_item_index, item_rows in sorted(by_item.items()):
        entry = item_store.get(str(game_id), line_item_index)
        if entry is None:
            skipped_items.append(line_item_index)
            continue
        our_median = entry.features.get("median") or 0.0
        if our_median <= 0:
            skipped_items.append(line_item_index)
            continue
        txn_log.append_batch(str(game_id), line_item_index, entry.bucket_id, our_median, item_rows)
        for row in item_rows:
            ratio = market_ratio(row, our_median, eval_client.TEAM)
            if ratio is not None:
                ratios[entry.bucket_id].append(ratio)

    updated_buckets = []
    for bucket_id, bucket_ratios in sorted(ratios.items()):
        row = bucket_store.apply_market_ratio(bucket_id, statistics.median(bucket_ratios))
        updated_buckets.append(f"{bucket_id} x{row.factor:.2f}")

    bucket_store.save()
    if not dry_run:
        mark_ingested(game_id, ingested_path)
    return {
        "game_id": game_id,
        "transaction_rows": len(rows),
        "items_seen": len(by_item),
        "items_skipped": skipped_items,
        "buckets_updated": updated_buckets,
    }


def summarize_pricing(review_record: dict) -> None:
    """Console digest of whether our own a/b were too high/low, per item this game.

    Doesn't re-derive fair/fraud itself -- consumes c2f.review's already-computed,
    already-validated per-item record (verdict, penalty_cost, wrong_accept_cost), which
    needs every opponent's own transactions to resolve (see module docstring's "standing
    disagreement" note: telling a wrongly-accepted fraud charge from a correctly-accepted
    fair one needs a second team's data, not just our own team-scoped transaction rows).
    Call with the dict review.log_review()/review.review() returns for a game.
    """
    game_id = review_record["game_id"]
    items = [it for it in review_record["items"] if it["verdict"] != "zero"]
    if not items:
        print(f"[eval] game {game_id}: no priced items to review")
        return
    print(f"[eval] game {game_id}: our a/b vs the field, {len(items)} priced items")
    for it in items:
        a_note = "OK (fair)" if it["verdict"] == "fair" else "TOO HIGH (fraud)"
        b_notes = []
        if it["penalty_cost"] > 0:
            b_notes.append(
                f"too low, cost {it['penalty_cost']:.0f} (wrongly rejected a fair charge)"
            )
        if it["wrong_accept_cost"] > 0:
            b_notes.append(
                f"too high, cost {it['wrong_accept_cost']:.0f} (accepted a fraud charge)"
            )
        b_note = "; ".join(b_notes) if b_notes else "OK"
        desc = it["description"][:40]
        # a is None for a fraud charge nobody paid when our own run log is missing that
        # game -- review.print_review guards the same case.
        a = f"{it['a']:.0f}" if it["a"] is not None else "?"
        print(f"  pos {it['position']:>2} [{desc}]  a={a} {a_note}  b={it['b'] or 0:.0f} {b_note}")


def main() -> None:
    """uv run python -m c2f.eval_ingest <game_id>   ingest one game
    uv run python -m c2f.eval_ingest                 ingest every completed game not yet ingested
    """
    item_store, bucket_store, txn_log = open_stores()
    if len(sys.argv) > 1:
        print(ingest_game(int(sys.argv[1]), item_store, bucket_store, txn_log))
        return
    done = ingested_games()
    for g in api.leaderboard_games():
        if g["status"] == "completed" and g["id"] not in done:
            print(ingest_game(g["id"], item_store, bucket_store, txn_log))


if __name__ == "__main__":
    main()
