import pytest

from c2f import eval_ingest
from c2f.bucket_estimator import BucketStore, ItemStore, TransactionLog
from c2f.eval_ingest import ingest_game, ingested_games, record_submission, summarize_pricing
from c2f.models import Estimate, LineItem, Submission


def make_stores(tmp_path):
    return (
        ItemStore(tmp_path / "items.csv"),
        BucketStore(tmp_path / "buckets.csv"),
        TransactionLog(tmp_path / "transactions.csv"),
    )


def test_ingest_game_matches_the_hand_validated_estimate(tmp_path):
    """Game 2's real transactions for line item 1 (from bucket_estimator.py's own demo):
    market prices [310, 108, 43.97, 180, 300, 76.5] -> median 144, heuristic 150 -> 148.8."""
    item_store, bucket_store, txn_log = make_stores(tmp_path)
    item_store.record(
        game_id="2", line_item_index=1, bucket_id="example_bucket", our_a=286.99, our_b=305.0
    )
    bucket_store.seed("example_bucket", heuristic=150.0, kappa=4.0)

    result = ingest_game(
        2, item_store, bucket_store, txn_log, ingested_path=tmp_path / "ingested.json", dry_run=True
    )

    assert result["buckets_updated"] == ["example_bucket"]
    assert result["items_skipped_no_bucket"] == []
    row = bucket_store.get("example_bucket")
    assert row.estimate == pytest.approx(148.8)
    assert row.n_market_obs == 1


def test_ingest_game_is_idempotent(tmp_path):
    item_store, bucket_store, txn_log = make_stores(tmp_path)
    item_store.record(
        game_id="2", line_item_index=1, bucket_id="example_bucket", our_a=286.99, our_b=305.0
    )
    bucket_store.seed("example_bucket", heuristic=150.0, kappa=4.0)
    ingested_path = tmp_path / "ingested.json"

    first = ingest_game(
        2, item_store, bucket_store, txn_log, ingested_path=ingested_path, dry_run=True
    )
    estimate_after_first = bucket_store.get("example_bucket").estimate
    n_obs_after_first = bucket_store.get("example_bucket").n_market_obs

    second = ingest_game(
        2, item_store, bucket_store, txn_log, ingested_path=ingested_path, dry_run=True
    )

    assert first["buckets_updated"] == ["example_bucket"]
    assert second == {"game_id": 2, "skipped": "already_ingested"}
    assert bucket_store.get("example_bucket").estimate == estimate_after_first
    assert bucket_store.get("example_bucket").n_market_obs == n_obs_after_first
    assert 2 in ingested_games(ingested_path)


def test_ingest_game_auto_seeds_an_unseeded_bucket(tmp_path):
    """Regression test: nothing in the submission pipeline calls BucketStore.seed() itself --
    apply_market_observation() used to raise KeyError for any bucket_id never manually seeded,
    which is every real bucket the first time it's touched. ingest_game() must seed lazily from
    the item's own recorded median instead of assuming something else seeded it first."""
    item_store, bucket_store, txn_log = make_stores(tmp_path)
    item_store.record(
        game_id="2",
        line_item_index=1,
        bucket_id="example_bucket",
        our_a=286.99,
        our_b=305.0,
        features={"median": 150.0},
    )
    assert bucket_store.get("example_bucket") is None  # not manually seeded

    result = ingest_game(
        2, item_store, bucket_store, txn_log, ingested_path=tmp_path / "ingested.json", dry_run=True
    )

    assert result["buckets_updated"] == ["example_bucket"]
    row = bucket_store.get("example_bucket")
    assert row is not None
    assert row.heuristic == 150.0
    assert row.estimate == pytest.approx(148.8)  # same math as the manually-seeded case


def test_ingest_game_skips_item_with_no_usable_median_to_seed_from(tmp_path):
    item_store, bucket_store, txn_log = make_stores(tmp_path)
    item_store.record(
        game_id="2", line_item_index=1, bucket_id="example_bucket", our_a=286.99, our_b=305.0
    )  # no features -> no median to seed from

    result = ingest_game(
        2, item_store, bucket_store, txn_log, ingested_path=tmp_path / "ingested.json", dry_run=True
    )

    assert result["items_skipped_no_bucket"] == [1]
    assert result["buckets_updated"] == []
    assert bucket_store.all_rows() == []


def test_fetch_failure_leaves_no_partial_state(tmp_path, monkeypatch):
    """If fetching transactions fails outright, nothing should be written and the game must
    not be marked ingested -- a retry has to be a clean re-fetch, not a partial replay."""
    item_store, bucket_store, txn_log = make_stores(tmp_path)
    item_store.record(
        game_id="2",
        line_item_index=1,
        bucket_id="example_bucket",
        our_a=286.99,
        our_b=305.0,
        features={"median": 150.0},
    )
    ingested_path = tmp_path / "ingested.json"

    def boom(*a, **k):
        raise eval_ingest.eval_client.TransactionsError("simulated network failure")

    monkeypatch.setattr(eval_ingest.eval_client, "fetch_transactions", boom)

    with pytest.raises(eval_ingest.eval_client.TransactionsError):
        ingest_game(2, item_store, bucket_store, txn_log, ingested_path=ingested_path, dry_run=True)

    assert 2 not in ingested_games(ingested_path)
    assert bucket_store.all_rows() == []
    assert not txn_log.path.exists() or txn_log._read_all() == []


def test_ingest_game_skips_items_with_no_item_store_entry(tmp_path):
    """No ItemStore entry for (game_id=2, line_item_index=1) -> skip gracefully, don't
    fabricate a bucket, don't touch BucketStore."""
    item_store, bucket_store, txn_log = make_stores(tmp_path)

    result = ingest_game(
        2, item_store, bucket_store, txn_log, ingested_path=tmp_path / "ingested.json", dry_run=True
    )

    assert result["items_skipped_no_bucket"] == [1]
    assert result["buckets_updated"] == []
    assert bucket_store.all_rows() == []
    # still marked ingested -- re-running won't re-fetch a game we already looked at
    assert 2 in ingested_games(tmp_path / "ingested.json")


def test_record_submission_writes_bucket_id_and_our_a_b(tmp_path):
    items = [
        LineItem(position=1, description="Wand streichen", quantity=10, unit="m2"),
        LineItem(position=2, description="Anfahrt", quantity=1, unit="psch"),
    ]
    priced = [
        Estimate(position=1, p_covered=0.9, median=150.0, sigma=0.3, kind="service", trade="maler"),
        Estimate(
            position=2, p_covered=0.2, median=40.0, sigma=0.4, kind="service", trade="allgemein"
        ),
    ]
    subs = [
        Submission(position=1, charge=145.0, limit=160.0),
        Submission(position=2, charge=0.0, limit=0.0),
    ]
    items_path = tmp_path / "items.csv"

    record_submission(5, items, priced, subs, items_path=items_path)

    store = ItemStore(items_path)
    row1 = store.get("5", 1)
    assert row1.bucket_id == "maler"
    assert row1.our_a == 145.0
    assert row1.our_b == 160.0
    assert row1.features["description"] == "Wand streichen"
    row2 = store.get("5", 2)
    assert row2.bucket_id == "allgemein"
    assert row2.our_a == 0.0


def test_default_paths_are_under_out_eval():
    """Not exercising open_stores() itself here -- calling it for real would create
    out/eval/*.csv as a side effect. Just check the constants it's built from."""
    assert eval_ingest.ITEMS_PATH == eval_ingest.OUT / "items.csv"
    assert eval_ingest.BUCKETS_PATH == eval_ingest.OUT / "buckets.csv"
    assert eval_ingest.TXN_LOG_PATH == eval_ingest.OUT / "transactions.csv"


def test_summarize_pricing_flags_high_charge_and_bad_limit(capsys):
    record = {
        "game_id": 3,
        "items": [
            {
                "position": 1,
                "description": "fair charge, accepted fine",
                "a": 100.0,
                "b": 120.0,
                "verdict": "fair",
                "penalty_cost": 0.0,
                "wrong_accept_cost": 0.0,
            },
            {
                "position": 2,
                "description": "we overcharged",
                "a": 500.0,
                "b": 550.0,
                "verdict": "fraud",
                "penalty_cost": 0.0,
                "wrong_accept_cost": 0.0,
            },
            {
                "position": 3,
                "description": "our b too strict, wrongly rejected a fair charge",
                "a": 80.0,
                "b": 90.0,
                "verdict": "fair",
                "penalty_cost": 25.0,
                "wrong_accept_cost": 0.0,
            },
            {
                "position": 4,
                "description": "didn't price this one",
                "a": 0.0,
                "b": 0.0,
                "verdict": "zero",
                "penalty_cost": 0.0,
                "wrong_accept_cost": 0.0,
            },
        ],
    }

    summarize_pricing(record)

    out = capsys.readouterr().out
    assert "game 3" in out
    assert "3 priced items" in out  # position 4 (verdict=zero) excluded
    assert "pos  1" in out and "OK (fair)" in out
    assert "pos  2" in out and "TOO HIGH (fraud)" in out
    assert "pos  3" in out and "too low, cost 25" in out
    assert "pos  4" not in out


def test_open_stores_uses_given_paths(tmp_path):
    item_store, bucket_store, txn_log = eval_ingest.open_stores(
        items_path=tmp_path / "items.csv",
        buckets_path=tmp_path / "buckets.csv",
        txn_log_path=tmp_path / "transactions.csv",
    )
    assert item_store.path == tmp_path / "items.csv"
    assert bucket_store.path == tmp_path / "buckets.csv"
    assert txn_log.path == tmp_path / "transactions.csv"
