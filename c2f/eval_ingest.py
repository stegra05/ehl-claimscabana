"""Per-item submission log: what we charged and what we believed, one row per line item.

Written by c2f/run.py right after a real submit (record_submission) and by nothing else, so
it never runs on the 1-minute case clock beyond one local CSV write. It exists to make our
own decisions addressable after the fact: for our issuer rows, rejected-but-still-paid means
our `a` was fair (<= t) and rejected-and-unpaid means it was fraud; for our reviewer rows, a
reject we still had to pay (the 1.5x penalty) means our `b` sat below the item's real t.
c2f/review.py computes the game-level version of this; this keeps it per item.

State location: state/eval/ is TRACKED, unlike out/. The item mapping is written at submit
time on the machine that played, and a teammate's clone can only resolve a game's
transactions against our own prices if it has that file. Transactions themselves refetch
from the API, so only this file needs to travel.

Upsert semantics match the game's own PUT /submissions: recording an item twice overwrites.
"""

from __future__ import annotations

import csv
import json
import os
import tempfile
from dataclasses import asdict, dataclass, fields
from datetime import UTC, datetime
from pathlib import Path

from c2f.models import Estimate, LineItem, Submission

OUT = Path("state/eval")
ITEMS_PATH = OUT / "items.csv"


@dataclass
class ItemRow:
    game_id: str
    line_item_index: int
    bucket_id: str  # the LLM-assessed trade (maler, sanitaer, ...), "unknown" if none
    our_a: float
    our_b: float
    features_json: str  # JSON-encoded dict; "{}" if no features recorded
    priced_at: str

    @property
    def features(self) -> dict:
        return json.loads(self.features_json) if self.features_json else {}


class ItemStore:
    """CSV-backed table, one row per (game_id, line_item_index)."""

    _FIELDNAMES = [f.name for f in fields(ItemRow) if f.name != "features"]

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._rows: dict[tuple[str, int], ItemRow] = {}
        if self.path.exists():
            self._load()

    def _load(self) -> None:
        with self.path.open("r", newline="") as f:
            for row in csv.DictReader(f):
                self._rows[(row["game_id"], int(row["line_item_index"]))] = ItemRow(
                    game_id=row["game_id"],
                    line_item_index=int(row["line_item_index"]),
                    bucket_id=row["bucket_id"],
                    our_a=float(row["our_a"]),
                    our_b=float(row["our_b"]),
                    features_json=row["features_json"],
                    priced_at=row["priced_at"],
                )

    def save(self) -> None:
        """Atomic write: temp file plus rename, so a crash never truncates the log."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=self._FIELDNAMES)
                writer.writeheader()
                for row in self._rows.values():
                    writer.writerow({k: v for k, v in asdict(row).items() if k in self._FIELDNAMES})
            os.replace(tmp_path, self.path)
        except Exception:
            os.unlink(tmp_path)
            raise

    def record(
        self,
        game_id: str,
        line_item_index: int,
        bucket_id: str,
        our_a: float,
        our_b: float,
        features: dict | None = None,
    ) -> ItemRow:
        """Upsert this item's pricing record and (optional) feature dict."""
        row = ItemRow(
            game_id=game_id,
            line_item_index=line_item_index,
            bucket_id=bucket_id,
            our_a=our_a,
            our_b=our_b,
            features_json=json.dumps(features or {}),
            priced_at=datetime.now(UTC).isoformat(),
        )
        self._rows[(game_id, line_item_index)] = row
        return row

    def get(self, game_id: str, line_item_index: int) -> ItemRow | None:
        return self._rows.get((game_id, line_item_index))


def record_submission(
    game_id: int,
    items: list[LineItem],
    priced: list[Estimate],
    subs: list[Submission],
    items_path: Path = ITEMS_PATH,
) -> None:
    """Called right after a real (non-dry) submit, with the item text and the assessment that
    produced each price, so a later pass can regress our own decisions against outcomes."""
    by_estimate = {e.position: e for e in priced}
    by_item = {i.position: i for i in items}
    item_store = ItemStore(items_path)
    for s in subs:
        e = by_estimate.get(s.position)
        i = by_item.get(s.position)
        item_store.record(
            game_id=str(game_id),
            line_item_index=s.position,
            bucket_id=e.trade if e and e.trade else "unknown",
            our_a=s.charge,
            our_b=s.limit,
            features={
                "description": i.description if i else "",
                "quantity": i.quantity if i else None,
                "unit": i.unit if i else "",
                "kind": e.kind if e else "",
                "median": e.median if e else None,
                "sigma": e.sigma if e else None,
                "p_covered": e.p_covered if e else None,
                "comparable_median": e.comparable_median if e else None,
                "comparable_supported_median": (e.comparable_supported_median if e else None),
                "comparable_count": e.comparable_count if e else 0,
                "comparable_eligible": e.comparable_eligible if e else False,
                "comparable_sources": e.comparable_sources if e else [],
            },
        )
    item_store.save()


def summarize_pricing(review_record: dict) -> None:
    """Console digest of whether our own a/b were too high or too low, per item this game.

    Consumes c2f.review's already-computed per-item verdict rather than re-deriving it:
    telling a wrongly-accepted fraud charge from a correctly-accepted fair one needs every
    opponent's transactions, which c2f/review.py already pulls.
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
