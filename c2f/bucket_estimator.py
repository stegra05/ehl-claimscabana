"""
Claim to Fame — bucket-level fair-value estimator, state store, and
transaction log.

The true threshold `t` is never exposed to teams, so nothing here estimates
it. What the leaderboard's /transactions endpoint does expose, whenever we
are the reviewer, is every other team's settled amount for the same line
item: a noisy, UNVERIFIED proxy for what a disciplined field thinks the
item is worth. (`amount` is the real per-reviewer settlement, not the
issuer's raw asking price — see c2f/review.py, validated against an exact
income reconciliation, and docs/eval_pipeline_handover.md §3.)

WHAT A BUCKET LEARNS: a scale-free correction factor, not a price.

A bucket is currently a trade (`maler`, `sanitaer`, ...), which pools line
items spanning orders of magnitude: a 40 EUR touch-up and a 3000 EUR
repaint are both `maler`. Averaging their absolute amounts produces a
number that describes neither. So a bucket does not store a price at all.
It stores the log-ratio between what the field charges and what our own
per-item heuristic (the LLM's gross-total median, same basis as `amount`)
said the item was worth:

    y = log(field amount / our median for that same item)

That quantity is scale-free: the touch-up and the repaint both contribute
y ~ 0 when the field agrees with us, and y ~ +0.2 when the field prices
20% above us, regardless of size. The bucket estimate is the shrunk mean
of y, applied back to each item's own median at pricing time. Pooling
across magnitudes is now the point rather than the bug.

This also makes the coarse `unknown` bucket (items with no assessed trade)
merely imprecise instead of actively wrong: it learns an average field
bias across a mixed bag, still applied proportionally per item.

The acceptance record (`acceptance_pairs`) stays raw material for a
P(accept | price) curve, to be fit separately. IMPORTANT GUARDRAIL:
nothing in this data ever signals when a price has drifted into the fraud
zone (that penalty is real per the game rules, just invisible to this
feed) — an acceptance curve should only ever fine-tune how close to the
estimate to price, never justify pricing above it.

Dependency-free (stdlib only).
"""

from __future__ import annotations

import csv
import json
import math
import os
import statistics
import tempfile
from dataclasses import asdict, dataclass, fields
from datetime import UTC, datetime
from pathlib import Path

# Prior spread of log(field / heuristic) before any observation: 0.25 means the field is
# expected within roughly +-28% of our heuristic. Replaced by the observed spread as data
# accumulates.
BASE_LOG_SPREAD = 0.25

# ---------------------------------------------------------------------------
# 1. The blending formula — shrinkage on the log-ratio, not on the price
# ---------------------------------------------------------------------------


def update_log_ratio(kappa: float, sum_log_ratio: float, n_obs: int) -> float:
    """
    Shrunk mean of log(field amount / our heuristic median), the bucket's
    scale-free correction factor.

        log_ratio = (kappa * 0 + sum_log_ratio) / (kappa + n_obs)

    The prior mean is 0, meaning "the field agrees with our heuristic", so
    an unobserved bucket applies no correction and the per-item heuristic
    stands on its own. Usable from round one, exactly as the previous
    price-space version was.
    """
    return sum_log_ratio / (kappa + n_obs)


def update_log_spread(
    kappa: float,
    sum_log_ratio: float,
    sum_sq_log_ratio: float,
    n_obs: int,
    base: float = BASE_LOG_SPREAD,
) -> float:
    """
    Shrunk standard deviation of the observed log-ratios — how much the
    field disagrees with our heuristic, in scale-free terms. Shrinks toward
    `base` with the same kappa weight as the mean, so one wild round cannot
    collapse or explode the buffer. Needs two observations to have a spread
    at all; below that it is just `base`.
    """
    if n_obs < 2:
        return base
    mean = sum_log_ratio / n_obs
    variance = max(0.0, sum_sq_log_ratio / n_obs - mean * mean)
    return (kappa * base + n_obs * math.sqrt(variance)) / (kappa + n_obs)


def price_item(
    median: float, log_ratio: float, log_spread: float, small_markdown: float = 0.02
) -> tuple[float, float]:
    """
    Apply a bucket's correction to ONE item's own heuristic median, giving
    that item's charge price `a` and acceptance limit `b`.

    Both the correction and the buffer are multiplicative, so the same
    bucket state prices a 40 EUR item and a 3000 EUR item correctly. `b`
    sits one log-spread below the estimate, using the same cost-asymmetry
    reasoning as before (false-accept presumably costs more than
    false-reject — we just cannot verify the exact ratio without t).
    """
    estimate = median * math.exp(log_ratio)
    a = max(0.0, estimate * (1 - small_markdown))
    b = max(0.0, estimate * math.exp(-log_spread))
    return a, b


# ---------------------------------------------------------------------------
# 2. The "sheet" — per-bucket state store
# ---------------------------------------------------------------------------


@dataclass
class BucketRow:
    bucket_id: str
    kappa: float
    sum_log_ratio: float
    sum_sq_log_ratio: float
    n_obs: int
    log_ratio: float
    log_spread: float
    updated_at: str

    @property
    def factor(self) -> float:
        """Human-readable form of log_ratio: 1.12 means the field prices this
        bucket 12% above our heuristic."""
        return math.exp(self.log_ratio)

    def price(self, median: float, small_markdown: float = 0.02) -> tuple[float, float]:
        """This bucket's correction applied to one item's heuristic median."""
        return price_item(median, self.log_ratio, self.log_spread, small_markdown)


class BucketStore:
    """CSV-backed table of per-bucket estimator state. One row per bucket_id.

    Holds no absolute prices: a bucket spans line items of wildly different
    size, so only the scale-free correction lives here. Prices come from
    BucketRow.price(item_median) at the point of use.
    """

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
                    kappa=float(row["kappa"]),
                    sum_log_ratio=float(row["sum_log_ratio"]),
                    sum_sq_log_ratio=float(row["sum_sq_log_ratio"]),
                    n_obs=int(row["n_obs"]),
                    log_ratio=float(row["log_ratio"]),
                    log_spread=float(row["log_spread"]),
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

    def seed(self, bucket_id: str, kappa: float = 4.0) -> BucketRow:
        """Register a bucket with no correction yet, if not already present.

        Takes no heuristic: the heuristic is a per-item quantity now, not a
        per-bucket one. Callers rarely need this — apply_market_ratio()
        seeds on demand.
        """
        if bucket_id in self._rows:
            return self._rows[bucket_id]
        row = BucketRow(
            bucket_id=bucket_id,
            kappa=kappa,
            sum_log_ratio=0.0,
            sum_sq_log_ratio=0.0,
            n_obs=0,
            log_ratio=0.0,
            log_spread=BASE_LOG_SPREAD,
            updated_at=_now(),
        )
        self._rows[bucket_id] = row
        return row

    def get(self, bucket_id: str) -> BucketRow | None:
        return self._rows.get(bucket_id)

    def apply_market_ratio(self, bucket_id: str, ratio: float, kappa: float = 4.0) -> BucketRow:
        """
        Fold one market observation into the bucket, where `ratio` is
        (field amount / our own heuristic median) for the same line item —
        typically the median of that ratio across the field this round.

        Seeds the bucket on demand: an unseen bucket_id is the normal case
        the first time any real game touches a trade, not an error.
        """
        if ratio <= 0:
            raise ValueError(f"bucket '{bucket_id}': ratio must be positive, got {ratio!r}")
        row = self._rows.get(bucket_id) or self.seed(bucket_id, kappa=kappa)

        y = math.log(ratio)
        row.sum_log_ratio += y
        row.sum_sq_log_ratio += y * y
        row.n_obs += 1
        row.log_ratio = update_log_ratio(row.kappa, row.sum_log_ratio, row.n_obs)
        row.log_spread = update_log_spread(
            row.kappa, row.sum_log_ratio, row.sum_sq_log_ratio, row.n_obs
        )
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
    "our_median",
    "issuer",
    "reviewer",
    "amount",
    "accepted",
]


def market_ratio(row: dict, our_median: float, own_team: str) -> float | None:
    """
    (field amount / our heuristic median) for one transaction row, or None
    if the row carries no market signal.

    Only rows where ANOTHER team issued and we reviewed say anything about
    what the field charges. Zero amounts are non-submitting teams (the game
    default), not real prices. Accepts both raw API rows and rows read back
    from the CSV log, since it only touches issuer/reviewer/amount.
    """
    if row["reviewer"] != own_team or row["issuer"] == own_team:
        return None
    amount = float(row["amount"])
    if amount <= 0 or our_median <= 0:
        return None
    return amount / our_median


class TransactionLog:
    """
    Append-only CSV log of raw transaction rows pulled from the
    leaderboard's /transactions endpoint, tagged with our own bucket_id and
    the heuristic median we had for that (game_id, line_item_index). The
    median is denormalised into each row on purpose: it is what makes a row
    interpretable on its own, since an amount only means something relative
    to what we thought the item was worth.

    Two things get derived from this:

      - market_ratios(bucket_id): the full history of field-vs-heuristic
        ratios for this bucket. Kept for later analysis and regression, NOT
        for feeding the shrinkage each round — see c2f/eval_ingest.py,
        which folds only the current game's ratios so history is not
        re-counted as fresh evidence every time.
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
        self,
        game_id: str,
        line_item_index: int,
        bucket_id: str,
        our_median: float,
        items: list[dict],
    ) -> None:
        """items = the raw `items` list from the /transactions API response,
        filtered to rows for this one (game_id, line_item_index), which
        you've mapped to bucket_id and priced at our_median."""
        with self.path.open("a", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=_TXN_FIELDS)
            for item in items:
                writer.writerow(
                    {
                        "logged_at": _now(),
                        "game_id": game_id,
                        "line_item_index": line_item_index,
                        "bucket_id": bucket_id,
                        "our_median": our_median,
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

    def market_ratios(self, bucket_id: str) -> list[float]:
        """Every (field amount / our median) ratio logged for this bucket,
        across all games. Scale-free, so ratios from a 40 EUR item and a
        3000 EUR item are directly comparable."""
        out = []
        for row in self._read_all():
            if row["bucket_id"] != bucket_id:
                continue
            ratio = market_ratio(row, float(row["our_median"]), self.own_team)
            if ratio is not None:
                out.append(ratio)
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
    that decision. `features["median"]` in particular is the per-item
    heuristic every market ratio is measured against, so an item recorded
    without it carries no market signal at all.

    That feature dict also makes this the natural feature store for a later
    regression model — one row per item, joinable against bucket_id or
    against TransactionLog's outcome data by (game_id, line_item_index).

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

    bucket_id = "maler"  # in real use: the LLM-assessed trade for this line item
    our_median = 150.0  # our own heuristic gross total for THIS item

    log.append_batch(
        game_id="2",
        line_item_index=1,
        bucket_id=bucket_id,
        our_median=our_median,
        items=game2_line_item_1,
    )

    ratios = log.market_ratios(bucket_id)
    print("Field / heuristic ratios observed:", [round(r, 3) for r in ratios])
    signal = statistics.median(ratios)
    print(f"Median ratio: {signal:.3f}  (the field charges {signal:.2f}x our heuristic)")

    row = store.apply_market_ratio(bucket_id, signal)
    print("Updated bucket:", row)

    # The same bucket state prices items orders of magnitude apart, correctly.
    for median in (40.0, 150.0, 3000.0):
        a, b = row.price(median)
        print(f"  item median {median:>7.0f} -> a {a:>8.2f}  b {b:>8.2f}")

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
        features={"median": our_median},
    )
    print("Recorded item:", item_row)
    print("Items in this bucket:", [r.line_item_index for r in items.for_bucket(bucket_id)])

    store.save()
    items.save()
    print(f"\nWrote sheet    -> {store.path.resolve()}")
    print(f"Wrote log      -> {log.path.resolve()}")
    print(f"Wrote items    -> {items.path.resolve()}")
