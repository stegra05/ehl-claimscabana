import pytest

from c2f import eval_client
from c2f.eval_client import TransactionsError, fetch_transactions


def test_dry_run_reads_the_real_fixture():
    rows = fetch_transactions(2, dry_run=True)
    assert len(rows) == 11
    assert {r["issuer"] for r in rows} >= {"Alpha", "Oasis", "Codacabana"}


def test_pagination_stops_at_total_pages(tmp_path):
    (tmp_path / "transactions_game9_page1.json").write_text(
        '{"items": [{"issuer": "a", "reviewer": "Codacabana", "line_item_index": 1,'
        ' "accepted": true, "amount": 10.0}, {"issuer": "b", "reviewer": "Codacabana",'
        ' "line_item_index": 1, "accepted": true, "amount": 20.0}],'
        ' "page": 1, "page_size": 2, "total": 3, "total_pages": 2}'
    )
    (tmp_path / "transactions_game9_page2.json").write_text(
        '{"items": [{"issuer": "c", "reviewer": "Codacabana", "line_item_index": 1,'
        ' "accepted": true, "amount": 30.0}],'
        ' "page": 2, "page_size": 2, "total": 3, "total_pages": 2}'
    )
    rows = fetch_transactions(9, dry_run=True, fixture_dir=tmp_path)
    assert [r["amount"] for r in rows] == [10.0, 20.0, 30.0]


def test_pagination_stops_on_short_page_without_total_pages(tmp_path):
    (tmp_path / "transactions_game7_page1.json").write_text(
        '{"items": [{"issuer": "a", "reviewer": "Codacabana", "line_item_index": 1,'
        ' "accepted": true, "amount": 10.0}], "page": 1, "page_size": 100, "total": 1}'
    )
    rows = fetch_transactions(7, dry_run=True, fixture_dir=tmp_path)
    assert len(rows) == 1
    assert not (tmp_path / "transactions_game7_page2.json").exists()


def test_missing_items_key_raises(tmp_path):
    (tmp_path / "transactions_game3_page1.json").write_text('{"page": 1, "total": 0}')
    with pytest.raises(TransactionsError, match="missing 'items'"):
        fetch_transactions(3, dry_run=True, fixture_dir=tmp_path)


def test_row_missing_expected_fields_raises(tmp_path):
    (tmp_path / "transactions_game4_page1.json").write_text(
        '{"items": [{"issuer": "a"}], "page": 1, "total": 1, "total_pages": 1}'
    )
    with pytest.raises(TransactionsError, match="missing expected fields"):
        fetch_transactions(4, dry_run=True, fixture_dir=tmp_path)


def test_non_200_raises(monkeypatch):
    class FakeResponse:
        status_code = 500
        text = "server error"

    monkeypatch.setattr(eval_client.requests, "get", lambda *a, **k: FakeResponse())
    with pytest.raises(TransactionsError, match="HTTP 500"):
        fetch_transactions(1)


def test_auth_defaults_to_none(monkeypatch):
    monkeypatch.delenv("EVAL_AUTH_MODE", raising=False)
    monkeypatch.delenv("TEAM_API_KEY", raising=False)
    assert eval_client._auth_headers() == {}


def test_auth_attaches_key_when_team_api_key_set(monkeypatch):
    monkeypatch.delenv("EVAL_AUTH_MODE", raising=False)
    monkeypatch.setenv("TEAM_API_KEY", "secret123")
    assert eval_client._auth_headers() == {"X-API-Key": "secret123"}


def test_auth_mode_can_be_forced_to_none(monkeypatch):
    monkeypatch.setenv("EVAL_AUTH_MODE", "none")
    monkeypatch.setenv("TEAM_API_KEY", "secret123")
    assert eval_client._auth_headers() == {}


def test_team_is_hardcoded_not_configurable():
    """TEAM must never be read from env or accepted as a call argument — see module
    docstring. fetch_transactions() takes no team parameter at all."""
    import inspect

    assert "team" not in inspect.signature(fetch_transactions).parameters
    assert eval_client.TEAM == "Codacabana"


def test_dry_run_is_off_by_default():
    """Fixture replay must be opt-in: any caller that forgets the flag talks to the live
    endpoint rather than silently folding canned rows into the estimator."""
    import inspect

    assert inspect.signature(fetch_transactions).parameters["dry_run"].default is False
