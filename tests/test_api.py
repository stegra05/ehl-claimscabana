import requests

from c2f import api
from c2f.models import Submission


class Response:
    def __init__(self, rows):
        self.rows = rows

    def raise_for_status(self):
        return None

    def json(self):
        return self.rows


def transaction(issuer: str, amount: float) -> dict:
    return {
        "issuer": issuer,
        "reviewer": "Codacabana",
        "line_item_index": 1,
        "accepted": True,
        "amount": amount,
    }


def test_submit_retries_connection_error_and_validates_positions(monkeypatch):
    monkeypatch.setenv("TEAM_API_KEY", "test")
    monkeypatch.setattr(api.time, "sleep", lambda _: None)
    calls = 0

    def put(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise requests.ConnectionError("temporary")
        return Response(
            [
                {"line_item_index": 11},
                {"line_item_index": 13},
            ]
        )

    monkeypatch.setattr(api.requests, "put", put)
    response = api.submit(
        11,
        [
            Submission(position=11, charge=130, limit=0),
            Submission(position=13, charge=130, limit=0),
        ],
    )
    assert calls == 2
    assert [row["line_item_index"] for row in response] == [11, 13]


def test_submit_rejects_incomplete_acknowledgement(monkeypatch):
    monkeypatch.setenv("TEAM_API_KEY", "test")
    monkeypatch.setattr(api.time, "sleep", lambda _: None)
    monkeypatch.setattr(api.requests, "put", lambda *a, **k: Response([{"line_item_index": 11}]))

    try:
        api.submit(
            11,
            [
                Submission(position=11, charge=130, limit=0),
                Submission(position=13, charge=130, limit=0),
            ],
        )
    except RuntimeError as e:
        assert "expected [11, 13]" in str(e)
    else:
        raise AssertionError("incomplete acknowledgement was accepted")


def test_transactions_fetches_every_page(monkeypatch):
    pages = {
        1: {
            "items": [transaction("a", 10), transaction("b", 20)],
            "page": 1,
            "page_size": 2,
            "total_pages": 2,
        },
        2: {
            "items": [transaction("c", 30)],
            "page": 2,
            "page_size": 2,
            "total_pages": 2,
        },
    }
    seen = []

    def get(*args, **kwargs):
        page = kwargs["params"]["page"]
        seen.append(page)
        return Response(pages[page])

    monkeypatch.setattr(api.requests, "get", get)
    assert [row["amount"] for row in api.transactions(8, "Codacabana")] == [10, 20, 30]
    assert seen == [1, 2]


def test_transactions_rejects_malformed_rows(monkeypatch):
    monkeypatch.setattr(
        api.requests,
        "get",
        lambda *args, **kwargs: Response(
            {"items": [{"issuer": "a"}], "page": 1, "page_size": 1000, "total_pages": 1}
        ),
    )
    try:
        api.transactions(8, "Codacabana")
    except api.LeaderboardSchemaError as error:
        assert "misses required fields" in str(error)
    else:
        raise AssertionError("malformed transaction row was accepted")
