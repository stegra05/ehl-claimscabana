"""Game API (see cases/API_HANDBOOK.md) and public leaderboard API."""

import os
import time

import requests
from dotenv import load_dotenv

from c2f.models import Submission

load_dotenv()
BASE_URL = "https://c2f.public.quantco.cloud"
LEADERBOARD = f"{BASE_URL}/leaderboard/api"
SUBMIT_ATTEMPTS = 3
TRANSACTION_PAGE_SIZE = 1000
MAX_TRANSACTION_PAGES = 200
TRANSACTION_FIELDS = {"issuer", "reviewer", "line_item_index", "accepted", "amount"}


class LeaderboardSchemaError(RuntimeError):
    """A public leaderboard response does not match the schema the pipeline requires."""


def _headers() -> dict[str, str]:
    return {"X-API-Key": os.environ["TEAM_API_KEY"]}


def games() -> list[dict]:
    """All games with id and start_time. Game 0 is the permanent test game."""
    r = requests.get(f"{BASE_URL}/api/games/list", headers=_headers(), timeout=10)
    r.raise_for_status()
    return r.json()


def decryption_key(game_id: int) -> str:
    r = requests.get(f"{BASE_URL}/api/games/{game_id}/key", headers=_headers(), timeout=10)
    r.raise_for_status()
    return r.json()["decryption_key"]


def submit(game_id: int, submissions: list[Submission]) -> list[dict]:
    """Upsert line items; omitted items stay at 0/0. Index is the invoice position (1-based)."""
    payload = [
        {"index": s.position, "charge_price": s.charge, "acceptance_limit": s.limit}
        for s in submissions
    ]
    expected = {s.position for s in submissions}
    if len(expected) != len(submissions):
        raise ValueError("submission positions must be unique")
    for attempt in range(SUBMIT_ATTEMPTS):
        try:
            r = requests.put(
                f"{BASE_URL}/api/games/{game_id}/submissions",
                json=payload,
                headers=_headers(),
                timeout=10,
            )
            r.raise_for_status()
            response = r.json()
            returned = {row["line_item_index"] for row in response}
            if returned != expected or len(response) != len(submissions):
                raise RuntimeError(
                    f"submission acknowledgement positions {sorted(returned)}, "
                    f"expected {sorted(expected)}"
                )
            return response
        except requests.HTTPError as e:
            retryable = e.response is not None and (
                e.response.status_code == 429 or e.response.status_code >= 500
            )
            if not retryable or attempt == SUBMIT_ATTEMPTS - 1:
                raise
            time.sleep(0.25 * 2**attempt)
        except (requests.ConnectionError, requests.Timeout, RuntimeError):
            if attempt == SUBMIT_ATTEMPTS - 1:
                raise
            time.sleep(0.25 * 2**attempt)
    raise RuntimeError("unreachable")


def transactions(game_id: int, team: str) -> list[dict]:
    """Return every transaction row for one team and game, across all result pages."""
    items = []
    for page in range(1, MAX_TRANSACTION_PAGES + 1):
        r = requests.get(
            f"{LEADERBOARD}/transactions",
            params={
                "game_id": game_id,
                "team": team,
                "page": page,
                "page_size": TRANSACTION_PAGE_SIZE,
            },
            timeout=10,
        )
        r.raise_for_status()
        data = r.json()
        if not isinstance(data, dict) or not isinstance(data.get("items"), list):
            raise LeaderboardSchemaError(
                f"game {game_id} page {page}: expected an object with an items list"
            )
        page_items = data["items"]
        for row in page_items:
            if not isinstance(row, dict) or not TRANSACTION_FIELDS.issubset(row):
                raise LeaderboardSchemaError(
                    f"game {game_id} page {page}: transaction row misses required fields"
                )
        items.extend(page_items)
        total_pages = data.get("total_pages")
        if total_pages is not None and page >= total_pages:
            return items
        response_page_size = data.get("page_size", TRANSACTION_PAGE_SIZE)
        if len(page_items) < response_page_size:
            return items
    raise LeaderboardSchemaError(
        f"game {game_id}: transaction pagination exceeded {MAX_TRANSACTION_PAGES} pages"
    )


def leaderboard_games() -> list[dict]:
    """All games with id, start_time and status (scheduled, running, completed)."""
    r = requests.get(f"{LEADERBOARD}/games", params={"page_size": 1000}, timeout=10)
    r.raise_for_status()
    return r.json()["items"]


def performance(team: str, game_id: int) -> dict:
    r = requests.get(
        f"{LEADERBOARD}/performance", params={"team": team, "game_id": game_id}, timeout=10
    )
    r.raise_for_status()
    return r.json()


def standings(game_id: int) -> list[dict]:
    r = requests.get(
        f"{LEADERBOARD}/standings", params={"game_id": game_id, "page_size": 100}, timeout=10
    )
    r.raise_for_status()
    return r.json()["items"]
