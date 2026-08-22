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
