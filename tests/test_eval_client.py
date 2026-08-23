import inspect

import pytest

from c2f import eval_client
from c2f.eval_client import TransactionsError, fetch_transactions


def pages(*payloads):
    """Serve the given page payloads in order, so the pagination loop can be driven offline."""
    served = iter(payloads)

    def _fetch_page(game_id, page):
        return eval_client._validate_page(next(served), game_id, page)

    return _fetch_page


def row(issuer, amount):
    return {
        "issuer": issuer,
        "reviewer": "Claimscabana",
        "line_item_index": 1,
        "accepted": True,
        "amount": amount,
    }


def test_pagination_stops_at_total_pages(monkeypatch):
    monkeypatch.setattr(
        eval_client,
        "_fetch_page",
        pages(
            {"items": [row("a", 10.0), row("b", 20.0)], "page_size": 2, "total_pages": 2},
            {"items": [row("c", 30.0)], "page_size": 2, "total_pages": 2},
        ),
    )
    assert [r["amount"] for r in fetch_transactions(9)] == [10.0, 20.0, 30.0]


def test_pagination_stops_on_short_page_without_total_pages(monkeypatch):
    monkeypatch.setattr(eval_client, "_fetch_page", pages({"items": [row("a", 10.0)]}))
    assert len(fetch_transactions(7)) == 1  # a second page would exhaust the iterator


def test_missing_items_key_raises():
    with pytest.raises(TransactionsError, match="missing 'items'"):
        eval_client._validate_page({"page": 1, "total": 0}, 3, 1)


def test_row_missing_expected_fields_raises():
    with pytest.raises(TransactionsError, match="missing expected fields"):
        eval_client._validate_page({"items": [{"issuer": "a"}]}, 4, 1)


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
    assert "team" not in inspect.signature(fetch_transactions).parameters
    assert eval_client.TEAM == "Claimscabana"
