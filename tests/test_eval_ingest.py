import json
import math
from pathlib import Path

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


def test_ingest_game_folds_the_median_field_ratio(tmp_path):
    """Game 2's real transactions for line item 1: other teams' amounts
    [310, 108, 43.97, 180, 300, 76.5] against our own median of 150 give ratios
    [2.067, 0.72, 0.293, 1.2, 2.0, 0.51], median 0.96 -> log(0.96) shrunk by kappa 4 over
    (4 + 1) observations."""
    item_store, bucket_store, txn_log = make_stores(tmp_path)
    item_store.record(
        game_id="2",
        line_item_index=1,
        bucket_id="maler",
        our_a=286.99,
        our_b=305.0,
        features={"median": 150.0},
    )

    result = ingest_game(
        2, item_store, bucket_store, txn_log, ingested_path=tmp_path / "ingested.json", dry_run=True
    )

    assert result["items_skipped"] == []
    row = bucket_store.get("maler")
    assert row.n_obs == 1
    assert row.log_ratio == pytest.approx(math.log(0.96) / 5, rel=1e-3)
    assert row.factor == pytest.approx(0.9919, rel=1e-3)


def test_bucket_correction_is_scale_free(tmp_path):
    """The point of the whole rewrite: one `maler` bucket spans a 40 EUR touch-up and a
    3000 EUR repaint. Folding a 1.2x field ratio must move BOTH by 1.2x, not drag the small
    item toward the large one's absolute price."""
    item_store, bucket_store, txn_log = make_stores(tmp_path)
    bucket_store.seed("maler")
    # one clean observation: the field charges 1.2x what our heuristic said, kappa 0 so the
    # correction lands undiluted
    bucket_store.get("maler").kappa = 0.0
    bucket_store.apply_market_ratio("maler", 1.2)
    row = bucket_store.get("maler")

    a_small, _ = row.price(40.0)
    a_large, _ = row.price(3000.0)

    assert a_small == pytest.approx(40.0 * 1.2 * 0.98)
    assert a_large == pytest.approx(3000.0 * 1.2 * 0.98)
    assert a_large / a_small == pytest.approx(3000.0 / 40.0)  # relative sizes preserved


def test_items_of_different_magnitude_pool_into_one_observation(tmp_path):
    """Two items in the same bucket, 75x apart in size, each priced 1.2x above our heuristic
    by the field. The bucket must learn 'the field is 20% above us', not some average euro
    amount that fits neither item."""
    item_store, bucket_store, txn_log = make_stores(tmp_path)
    for index, median in ((1, 40.0), (2, 3000.0)):
        item_store.record(
            game_id="8",
            line_item_index=index,
            bucket_id="maler",
            our_a=median,
            our_b=median,
            features={"median": median},
        )
    fixtures = tmp_path / "fixtures"
    fixtures.mkdir()
    (fixtures / "transactions_game8_page1.json").write_text(
        json.dumps(
            {
                "items": [
                    {
                        "issuer": "Rival",
                        "reviewer": "Codacabana",
                        "line_item_index": 1,
                        "accepted": True,
                        "amount": 48.0,  # 1.2 x 40
                    },
                    {
                        "issuer": "Rival",
                        "reviewer": "Codacabana",
                        "line_item_index": 2,
                        "accepted": True,
                        "amount": 3600.0,  # 1.2 x 3000
                    },
                ],
                "page": 1,
                "page_size": 100,
                "total": 2,
                "total_pages": 1,
            }
        )
    )

    ingest_game(
        8,
        item_store,
        bucket_store,
        txn_log,
        ingested_path=tmp_path / "ingested.json",
        dry_run=True,
        fixture_dir=fixtures,
    )

    row = bucket_store.get("maler")
    assert row.n_obs == 1
    assert row.log_ratio == pytest.approx(math.log(1.2) / 5, rel=1e-6)


def test_only_this_games_rows_are_folded_not_the_whole_history(tmp_path):
    """Each round must contribute exactly one observation built from that round's rows. If
    ingest re-medianed the full transaction log, the second game's update would be pulled
    toward the first game's ratio instead of standing on its own."""
    item_store, bucket_store, txn_log = make_stores(tmp_path)
    fixtures = tmp_path / "fixtures"
    fixtures.mkdir()
    for game_id, amount in ((1, 300.0), (2, 100.0)):  # ratios 3.0 then 1.0 against median 100
        item_store.record(
            game_id=str(game_id),
            line_item_index=1,
            bucket_id="maler",
            our_a=100.0,
            our_b=100.0,
            features={"median": 100.0},
        )
        (fixtures / f"transactions_game{game_id}_page1.json").write_text(
            json.dumps(
                {
                    "items": [
                        {
                            "issuer": "Rival",
                            "reviewer": "Codacabana",
                            "line_item_index": 1,
                            "accepted": True,
                            "amount": amount,
                        }
                    ],
                    "page": 1,
                    "page_size": 100,
                    "total": 1,
                    "total_pages": 1,
                }
            )
        )

    for game_id in (1, 2):
        ingest_game(
            game_id,
            item_store,
            bucket_store,
            txn_log,
            ingested_path=tmp_path / "ingested.json",
            dry_run=True,
            fixture_dir=fixtures,
        )

    row = bucket_store.get("maler")
    assert row.n_obs == 2
    # sum of the two rounds' own log ratios, not a re-median of the pooled log
    assert row.sum_log_ratio == pytest.approx(math.log(3.0) + math.log(1.0))
    assert len(txn_log.market_ratios("maler")) == 2  # history is still there, just not refolded


def test_ingest_game_is_idempotent(tmp_path):
    item_store, bucket_store, txn_log = make_stores(tmp_path)
    item_store.record(
        game_id="2",
        line_item_index=1,
        bucket_id="maler",
        our_a=286.99,
        our_b=305.0,
        features={"median": 150.0},
    )
    ingested_path = tmp_path / "ingested.json"
    eval_ingest.mark_ingested(2, ingested_path)

    result = ingest_game(
        2, item_store, bucket_store, txn_log, ingested_path=ingested_path, dry_run=True
    )

    assert result == {"game_id": 2, "skipped": "already_ingested"}
    assert bucket_store.all_rows() == []
    assert txn_log._read_all() == []


def test_dry_run_does_not_mark_a_game_ingested(tmp_path):
    """A fixture rehearsal must not make the real ingest skip that game later."""
    item_store, bucket_store, txn_log = make_stores(tmp_path)
    item_store.record(
        game_id="2",
        line_item_index=1,
        bucket_id="maler",
        our_a=286.99,
        our_b=305.0,
        features={"median": 150.0},
    )
    ingested_path = tmp_path / "ingested.json"

    ingest_game(2, item_store, bucket_store, txn_log, ingested_path=ingested_path, dry_run=True)

    assert 2 not in ingested_games(ingested_path)


def test_ingest_game_needs_no_manual_seeding(tmp_path):
    """Regression test: apply_market_observation() used to raise KeyError for any bucket_id
    never manually seeded, which is every real bucket the first time it's touched -- and the
    raise landed after append_batch() had already written rows, so a retry duplicated them.
    Buckets carry no per-bucket heuristic now, so first touch just creates the row."""
    item_store, bucket_store, txn_log = make_stores(tmp_path)
    item_store.record(
        game_id="2",
        line_item_index=1,
        bucket_id="maler",
        our_a=286.99,
        our_b=305.0,
        features={"median": 150.0},
    )
    assert bucket_store.get("maler") is None

    result = ingest_game(
        2, item_store, bucket_store, txn_log, ingested_path=tmp_path / "ingested.json", dry_run=True
    )

    assert [b.split()[0] for b in result["buckets_updated"]] == ["maler"]
    assert bucket_store.get("maler") is not None


def test_ingest_game_skips_item_with_no_recorded_median(tmp_path):
    """Without our own median there is no ratio to compute, so the item carries no market
    signal at all -- skip it rather than fall back to an absolute amount."""
    item_store, bucket_store, txn_log = make_stores(tmp_path)
    item_store.record(
        game_id="2", line_item_index=1, bucket_id="maler", our_a=286.99, our_b=305.0
    )  # no features -> no median

    result = ingest_game(
        2, item_store, bucket_store, txn_log, ingested_path=tmp_path / "ingested.json", dry_run=True
    )

    assert result["items_skipped"] == [1]
    assert result["buckets_updated"] == []
    assert bucket_store.all_rows() == []


def test_fetch_failure_leaves_no_partial_state(tmp_path, monkeypatch):
    """If fetching transactions fails outright, nothing should be written and the game must
    not be marked ingested -- a retry has to be a clean re-fetch, not a partial replay."""
    item_store, bucket_store, txn_log = make_stores(tmp_path)
    item_store.record(
        game_id="2",
        line_item_index=1,
        bucket_id="maler",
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

    assert result["items_skipped"] == [1]
    assert result["buckets_updated"] == []
    assert bucket_store.all_rows() == []


def test_our_own_rows_are_not_market_signal(tmp_path):
    """Rows where WE issued are our own price echoed back; folding them in would make the
    bucket chase itself. Only other teams' charges to us count."""
    item_store, bucket_store, txn_log = make_stores(tmp_path)
    item_store.record(
        game_id="2",
        line_item_index=1,
        bucket_id="maler",
        our_a=286.99,
        our_b=305.0,
        features={"median": 150.0},
    )

    ingest_game(
        2, item_store, bucket_store, txn_log, ingested_path=tmp_path / "ingested.json", dry_run=True
    )

    ratios = txn_log.market_ratios("maler")
    assert len(ratios) == 6  # 11 fixture rows: 3 issued by us, 2 zero-amount non-submitters
    assert all(r != pytest.approx(286.99 / 150.0) for r in ratios)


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


def test_default_paths_are_under_tracked_state_eval():
    """state/eval is tracked so learned state travels between machines; out/ is scratch and
    gitignored. Not exercising open_stores() itself here -- calling it for real would create
    the CSVs as a side effect. Just check the constants it's built from."""
    assert eval_ingest.OUT == Path("state/eval")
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
            {
                # fraud charge nobody paid and no run log to recover it from: review.py
                # leaves a as None here, which used to crash the format string
                "position": 5,
                "description": "unpaid fraud, charge unknown",
                "a": None,
                "b": None,
                "verdict": "fraud",
                "penalty_cost": 0.0,
                "wrong_accept_cost": 0.0,
            },
        ],
    }

    summarize_pricing(record)

    out = capsys.readouterr().out
    assert "game 3" in out
    assert "4 priced items" in out  # position 4 (verdict=zero) excluded
    assert "pos  1" in out and "OK (fair)" in out
    assert "pos  2" in out and "TOO HIGH (fraud)" in out
    assert "pos  3" in out and "too low, cost 25" in out
    assert "pos  4" not in out
    assert "pos  5" in out and "a=?" in out  # unknown charge renders, doesn't crash


def test_open_stores_uses_given_paths(tmp_path):
    item_store, bucket_store, txn_log = eval_ingest.open_stores(
        items_path=tmp_path / "items.csv",
        buckets_path=tmp_path / "buckets.csv",
        txn_log_path=tmp_path / "transactions.csv",
    )
    assert item_store.path == tmp_path / "items.csv"
    assert bucket_store.path == tmp_path / "buckets.csv"
    assert txn_log.path == tmp_path / "transactions.csv"


def test_production_ingest_hits_the_live_endpoint(tmp_path, monkeypatch):
    """The hardcoded rows in c2f/bucket_estimator.py's demo block and tests/fixtures are
    replay material only. With dry_run left at its default, ingest_game must reach the
    leaderboard endpoint for the real game id, our team, page 1."""
    seen = []

    class FakeResponse:
        status_code = 200

        def json(self):
            return {"items": [], "page": 1, "page_size": 100, "total": 0, "total_pages": 1}

    def spy(url, **kwargs):
        seen.append((url, kwargs.get("params")))
        return FakeResponse()

    monkeypatch.setattr(eval_ingest.eval_client.requests, "get", spy)
    item_store, bucket_store, txn_log = make_stores(tmp_path)

    ingest_game(2, item_store, bucket_store, txn_log, ingested_path=tmp_path / "ingested.json")

    assert len(seen) == 1
    url, params = seen[0]
    assert url.endswith("/leaderboard/api/transactions")
    assert params == {"game_id": 2, "team": "Codacabana", "page": 1, "page_size": 100}
