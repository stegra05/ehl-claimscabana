"""The key poll must survive a transient network failure.

Game 78 was lost to a DNS error seven seconds before release: it escaped `wait_for_key`, took
`run_case` with it, and left only the provisional bid on 22 items.
"""

import time

import pytest
import requests

from c2f import api, run


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda _s: None)
    monkeypatch.setattr(run, "say", lambda *a, **k: None)


def _http_error(status: int) -> requests.HTTPError:
    response = requests.Response()
    response.status_code = status
    return requests.HTTPError(response=response)


def responses(monkeypatch, *outcomes):
    """Feed wait_for_key a scripted sequence; return the calls it actually made."""
    calls = []

    def fake(game_id):
        calls.append(game_id)
        outcome = outcomes[min(len(calls) - 1, len(outcomes) - 1)]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(api, "decryption_key", fake)
    return calls


def test_the_key_is_returned_once_the_game_starts(monkeypatch):
    responses(monkeypatch, _http_error(403), _http_error(403), "KEY")
    assert run.wait_for_key(78) == "KEY"


def test_a_dns_failure_is_retried_rather_than_losing_the_case(monkeypatch):
    """The game-78 failure exactly: a connection error, then the game starts."""
    boom = requests.ConnectionError("NameResolutionError")
    calls = responses(monkeypatch, boom, boom, "KEY")
    assert run.wait_for_key(78) == "KEY"
    assert len(calls) == 3


def test_a_timeout_and_a_server_error_are_retried_too(monkeypatch):
    responses(monkeypatch, requests.Timeout(), _http_error(500), _http_error(429), "KEY")
    assert run.wait_for_key(78) == "KEY"


def test_a_permanent_failure_still_gives_up_at_the_deadline(monkeypatch):
    """Retrying forever would run past the submission window; the deadline still bounds it."""
    monkeypatch.setattr(run, "KEY_TIMEOUT_SECONDS", 0)
    responses(monkeypatch, requests.ConnectionError("down"))
    with pytest.raises(TimeoutError):
        run.wait_for_key(78)


def test_a_non_request_error_is_not_swallowed(monkeypatch):
    """Only transport failures are worth retrying; a bug in our own code must surface."""
    responses(monkeypatch, ValueError("bug"))
    with pytest.raises(ValueError):
        run.wait_for_key(78)
