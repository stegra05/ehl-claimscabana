"""
Claim to Fame — bucket-level fair-value estimator, state store, and
transaction log.

REVISED after confirming the true fair-value threshold `t` and real
settlement amounts are NEVER exposed to teams — not via the documented API,
not via the leaderboard's /transactions endpoint. That endpoint only
returns {issuer, reviewer, line_item_index, accepted, amount}, where
`amount` is the issuer's own submitted charge price, echoed identically on
every row for that line item regardless of accept/reject outcome — not a
computed payout. Confirmed empirically across two separate games. See
eval_pipeline_handover.md §3 for the full reasoning.

This means the original "learn t from rejection outcomes" design (v1 of
this module) has no data source — there is no ground truth to shrink
toward, ever. What's left, and what this module now implements:

  1. Market-consensus blending: other teams' submitted charge prices for
     the same line item (visible whenever we're the reviewer) are a noisy,
     UNVERIFIED proxy for fair value — only as good as the field's own
     pricing discipline. Blended into the per-bucket estimate with the same
     shrinkage math as before, honestly relabeled.
  2. A transaction log of our own submitted charges and whether each
     reviewer accepted them (visible whenever we're the issuer) — raw
     material for an acceptance-probability curve P(accept | price), a
     well-posed thing to optimize even without ever seeing t. Fitting that
     curve (e.g. isotonic regression) is a follow-up step; this module logs
     the raw (price, accepted) pairs it needs.

The reference-price heuristic is now the PRIMARY estimate, not a cold-start
prior that gets corrected by ground truth. Market consensus is a secondary
nudge on top of it. IMPORTANT GUARDRAIL: nothing in this data ever signals
when a price has drifted into the fraud zone (that penalty is real per the
game rules, just invisible to this feed) — the acceptance curve should only
ever fine-tune how close to the estimate to price, never justify pricing
above it. See handover doc for the full argument.

Dependency-free (stdlib only).
"""

from __future__ import annotations

import csv
import json
import os
import statistics
import tempfile
from dataclasses import asdict, dataclass, fields
from datetime import UTC, datetime
from pathlib import Path

# ---------------------------------------------------------------------------
# 1. The blending formula (same shrinkage math as v1, honestly relabeled)
# ---------------------------------------------------------------------------


def update_fair_value_estimate(
    heuristic: float, kappa: float, sum_market_obs: float, n_market_obs: int
) -> float:
    """
    Shrinkage estimate of a bucket's fair value, blending the reference-price
    heuristic with observed market-consensus prices (what OTHER teams charge
    for the same line item, when we're the reviewer).

        estimate = (kappa * heuristic + sum_market_obs) / (kappa + n_market_obs)

    NOT an estimate of the secret threshold t — t is never exposed. This is
    an estimate of what a rational field converges toward, which is only as
    good as the field's own pricing discipline. Degrades to `heuristic` when
    n_market_obs=0, so it's usable from round one.
    """
    return (kappa * heuristic + sum_market_obs) / (kappa + n_market_obs)


def default_buffer(base_uncertainty: float, n_market_obs: int) -> float:
    """Shrinks as market observations accumulate. Placeholder — replace with
    the spread (stdev/IQR) of observed market prices once real data flows."""
    return base_uncertainty / ((1 + n_market_obs) ** 0.5)


def price_from_estimate(
    estimate: float, small_markdown: float, buffer: float
) -> tuple[float, float]:
    """
    `a` sits just under the estimate. `b` sits estimate minus a buffer, using
    the same cost-asymmetry reasoning as before (false-accept still
    presumably costs more than false-reject — we just can't verify the
    exact ratio without t). No fraud-zone guardrail exists in this data, so
    staying conservatively under the estimate is the only lever available
    against overcharging.
    """
    a = max(0.0, estimate * (1 - small_markdown))
    b = max(0.0, estimate - buffer)
    return a, b


# ---------------------------------------------------------------------------
# 2. The "sheet" — per-bucket state store
# ---------------------------------------------------------------------------


@dataclass
class BucketRow:
    bucket_id: str
    heuristic: float
    kappa: float
    sum_market_obs: float
    n_market_obs: int
    estimate: float
    buffer: float
    a: float
    b: float
    updated_at: str


class BucketStore:
    """CSV-backed table of per-bucket estimator state. One row per bucket_id."""

    _FIELDNAMES = [f.name for f in fields(BucketRow)]

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._rows: dict[str, BucketRow] = {}
        if self.path.exists():
            self._load()

    def _load(self) -> None:
        with self.path.open("r", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                self._rows[row["bucket_id"]] = BucketRow(
                    bucket_id=row["bucket_id"],
                    heuristic=float(row["heuristic"]),
                    kappa=float(row["kappa"]),
                    sum_market_obs=float(row["sum_market_obs"]),
                    n_market_obs=int(row["n_market_obs"]),
                    estimate=float(row["estimate"]),
                    buffer=float(row["buffer"]),
                    a=float(row["a"]),
                    b=float(row["b"]),
                    updated_at=row["updated_at"],
                )

    def save(self) -> None:
        """Atomic write: temp file + rename, so a concurrent reader (e.g. the
        submission pipeline) never sees a half-written sheet."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=self._FIELDNAMES)
                writer.writeheader()
                for row in self._rows.values():
                    writer.writerow(asdict(row))
            os.replace(tmp_path, self.path)
        except Exception:
            os.unlink(tmp_path)
            raise

    def seed(self, bucket_id: str, heuristic: float, kappa: float = 4.0) -> BucketRow:
        """Register a new bucket from the reference-price table, if not already present."""
        if bucket_id in self._rows:
            return self._rows[bucket_id]
        row = BucketRow(
            bucket_id=bucket_id,
            heuristic=heuristic,
            kappa=kappa,
            sum_market_obs=0.0,
            n_market_obs=0,
            estimate=heuristic,
            buffer=heuristic * 0.2,  # placeholder starting buffer — tune
            a=heuristic,
            b=heuristic,
            updated_at=_now(),
        )
        self._rows[bucket_id] = row
        return row

    def get(self, bucket_id: str) -> BucketRow | None:
        return self._rows.get(bucket_id)

    def apply_market_observation(
        self,
        bucket_id: str,
        market_price: float,
        small_markdown: float = 0.02,
        base_uncertainty: float | None = None,
    ) -> BucketRow:
        """
        Fold one market-consensus observation (e.g. the median of what other
        teams charged for this bucket's line item this round) into the
        estimate, and recompute a/b.
        """
        row = self._rows.get(bucket_id)
        if row is None:
            raise KeyError(
                f"Unknown bucket_id '{bucket_id}' — seed() it first from the heuristic table."
            )

        row.sum_market_obs += market_price
        row.n_market_obs += 1
        row.estimate = update_fair_value_estimate(
            row.heuristic, row.kappa, row.sum_market_obs, row.n_market_obs
        )

        if base_uncertainty is None:
            base_uncertainty = row.heuristic * 0.2
        row.buffer = default_buffer(base_uncertainty, row.n_market_obs)
        row.a, row.b = price_from_estimate(row.estimate, small_markdown, row.buffer)
        row.updated_at = _now()
        return row

    def all_rows(self) -> list[BucketRow]:
        return list(self._rows.values())


# ---------------------------------------------------------------------------
# 3. Transaction log — raw material for market-consensus + acceptance curve
# ---------------------------------------------------------------------------

_TXN_FIELDS = [
    "logged_at",
    "game_id",
    "line_item_index",
    "bucket_id",
    "issuer",
    "reviewer",
    "amount",
    "accepted",
]


class TransactionLog:
    """
    Append-only CSV log of raw transaction rows pulled from the leaderboard's
    /transactions endpoint, tagged with our own bucket_id for that
    (game_id, line_item_index). Two things get derived from this later:

      - market_prices(bucket_id): amounts OTHER teams charged for this
        bucket (rows where we're the reviewer) — feeds apply_market_observation.
      - acceptance_pairs(bucket_id): (our charged amount, accepted) pairs
        (rows where we're the issuer) — raw material for an acceptance
        curve, to be fit separately (not implemented here yet).
    """

    def __init__(self, path: str | Path, own_team: str = "Codacabana"):
        self.path = Path(path)
        self.own_team = own_team
        if not self.path.exists():
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("w", newline="") as f:
                csv.DictWriter(f, fieldnames=_TXN_FIELDS).writeheader()

    def append_batch(
        self, game_id: str, line_item_index: int, bucket_id: str, items: list[dict]
    ) -> None:
        """items = the raw `items` list from the /transactions API response,
        filtered to rows for this one (game_id, line_item_index), which
        you've mapped to bucket_id via your own feature extraction."""
        with self.path.open("a", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=_TXN_FIELDS)
            for item in items:
                writer.writerow(
                    {
                        "logged_at": _now(),
                        "game_id": game_id,
                        "line_item_index": line_item_index,
                        "bucket_id": bucket_id,
                        "issuer": item["issuer"],
                        "reviewer": item["reviewer"],
                        "amount": item["amount"],
                        "accepted": item["accepted"],
                    }
                )

    def _read_all(self) -> list[dict]:
        if not self.path.exists():
            return []
        with self.path.open("r", newline="") as f:
            return list(csv.DictReader(f))

    def market_prices(self, bucket_id: str, exclude_zero: bool = True) -> list[float]:
        """Amounts charged by OTHER issuing teams for this bucket (rows
        where we were the reviewer). Zero amounts are almost always
        non-submissions (the game default), not real prices — excluded by
        default."""
        out = []
        for row in self._read_all():
            if row["bucket_id"] != bucket_id:
                continue
            if row["reviewer"] != self.own_team or row["issuer"] == self.own_team:
                continue
            amount = float(row["amount"])
            if exclude_zero and amount == 0.0:
                continue
            out.append(amount)
        return out

    def acceptance_pairs(self, bucket_id: str) -> list[tuple[float, bool]]:
        """(our charged amount, accepted) pairs for this bucket, from rounds
        where we were the issuer — raw material for an acceptance curve."""
        out = []
        for row in self._read_all():
            if row["bucket_id"] != bucket_id:
                continue
            if row["issuer"] != self.own_team:
                continue
            out.append((float(row["amount"]), row["accepted"].strip().lower() == "true"))
        return out


def _now() -> str:
    return datetime.now(UTC).isoformat()


# ---------------------------------------------------------------------------
# 4. Items table — one row per concrete line item, not per transaction
# ---------------------------------------------------------------------------


@dataclass
class ItemRow:
    game_id: str
    line_item_index: int
    bucket_id: str
    our_a: float
    our_b: float
    features_json: str  # JSON-encoded dict; "{}" if no features recorded
    priced_at: str

    @property
    def features(self) -> dict:
        return json.loads(self.features_json) if self.features_json else {}


class ItemStore:
    """
    CSV-backed table, one row per (game_id, line_item_index) — the concrete
    claim line item, as opposed to BucketStore's aggregated-across-items
    view or TransactionLog's one-row-per-counterparty view.

    This is where item-level facts live: which bucket the item was mapped
    to, what WE ourselves submitted for it (`our_a`, `our_b` — note `our_b`
    never appears in the /transactions data; it only exists here, sourced
    from the submission pipeline), and whatever engineered features fed
    that decision. That last part makes this the natural feature store for
    a later regression model — one row per item, joinable against bucket_id
    or against TransactionLog's outcome data by (game_id, line_item_index).

    Upsert semantics (matching the game's own PUT /submissions behavior):
    calling record() again for the same item overwrites it.
    """

    _FIELDNAMES = [f.name for f in fields(ItemRow) if f.name != "features"]

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._rows: dict[tuple[str, int], ItemRow] = {}
        if self.path.exists():
            self._load()

    def _load(self) -> None:
        with self.path.open("r", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                key = (row["game_id"], int(row["line_item_index"]))
                self._rows[key] = ItemRow(
                    game_id=row["game_id"],
                    line_item_index=int(row["line_item_index"]),
                    bucket_id=row["bucket_id"],
                    our_a=float(row["our_a"]),
                    our_b=float(row["our_b"]),
                    features_json=row["features_json"],
                    priced_at=row["priced_at"],
                )

    def save(self) -> None:
        """Atomic write: temp file + rename, same pattern as BucketStore."""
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
            priced_at=_now(),
        )
        self._rows[(game_id, line_item_index)] = row
        return row

    def get(self, game_id: str, line_item_index: int) -> ItemRow | None:
        return self._rows.get((game_id, line_item_index))

    def for_bucket(self, bucket_id: str) -> list[ItemRow]:
        """All recorded items mapped to this bucket — e.g. for feeding a
        regression model's training set later."""
        return [row for row in self._rows.values() if row.bucket_id == bucket_id]


# ---------------------------------------------------------------------------
# Demo — run against real data pulled from the leaderboard endpoint
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    # A slice of real data from /leaderboard/api/transactions?game_id=2&team=Codacabana
    # (line item 1 only, trimmed to the rows that matter for this demo)
    game2_line_item_1 = [
        {
            "issuer": "Alpha",
            "reviewer": "Codacabana",
            "line_item_index": 1,
            "accepted": True,
            "amount": 0.0,
        },
        {
            "issuer": "AsianSuperNerds",
            "reviewer": "Codacabana",
            "line_item_index": 1,
            "accepted": False,
            "amount": 310.0,
        },
        {
            "issuer": "Bin busy",
            "reviewer": "Codacabana",
            "line_item_index": 1,
            "accepted": True,
            "amount": 108.0,
        },
        {
            "issuer": "Claims Renaissance",
            "reviewer": "Codacabana",
            "line_item_index": 1,
            "accepted": True,
            "amount": 0.0,
        },
        {
            "issuer": "Codacabana",
            "reviewer": "Alpha",
            "line_item_index": 1,
            "accepted": False,
            "amount": 286.99,
        },
        {
            "issuer": "Codacabana",
            "reviewer": "AsianSuperNerds",
            "line_item_index": 1,
            "accepted": True,
            "amount": 286.99,
        },
        {
            "issuer": "Codacabana",
            "reviewer": "Bin busy",
            "line_item_index": 1,
            "accepted": False,
            "amount": 286.99,
        },
        {
            "issuer": "Oasis",
            "reviewer": "Codacabana",
            "line_item_index": 1,
            "accepted": True,
            "amount": 43.97,
        },
        {
            "issuer": "TakeTheMoneyAndRun",
            "reviewer": "Codacabana",
            "line_item_index": 1,
            "accepted": True,
            "amount": 180.0,
        },
        {
            "issuer": "TBD",
            "reviewer": "Codacabana",
            "line_item_index": 1,
            "accepted": True,
            "amount": 300.0,
        },
        {
            "issuer": "Teamers",
            "reviewer": "Codacabana",
            "line_item_index": 1,
            "accepted": True,
            "amount": 76.5,
        },
    ]

    store = BucketStore("bucket_state.csv")
    log = TransactionLog("transactions_log.csv", own_team="Codacabana")
    items = ItemStore("items.csv")

    bucket_id = "example_bucket"  # in real use: derived from feature extraction on this case
    store.seed(bucket_id, heuristic=150.0, kappa=4.0)

    log.append_batch(game_id="2", line_item_index=1, bucket_id=bucket_id, items=game2_line_item_1)

    prices = log.market_prices(bucket_id)
    print("Market prices observed (other teams' charges):", prices)
    market_signal = statistics.median(prices)
    print("Median market price:", market_signal)

    row = store.apply_market_observation(bucket_id, market_signal)
    print("Updated estimate:", row)

    pairs = log.acceptance_pairs(bucket_id)
    print("Our own (charge, accepted) pairs this round:", pairs)

    # our_a=286.99 is the real charge Codacabana submitted for this item (visible
    # in every issuer row above). our_b never appears in /transactions data at
    # all — it only exists here, sourced from the submission pipeline's own log;
    # 305.0 is a placeholder consistent with the [300, 310) bound inferred earlier
    # from which reviewers accepted/rejected our charge.
    item_row = items.record(
        game_id="2",
        line_item_index=1,
        bucket_id=bucket_id,
        our_a=286.99,
        our_b=305.0,
        features={"note": "placeholder — real features come from the extraction pipeline"},
    )
    print("Recorded item:", item_row)
    print("Items in this bucket:", [r.line_item_index for r in items.for_bucket(bucket_id)])

    store.save()
    items.save()
    print(f"\nWrote sheet    -> {store.path.resolve()}")
    print(f"Wrote log      -> {log.path.resolve()}")
    print(f"Wrote items    -> {items.path.resolve()}")
