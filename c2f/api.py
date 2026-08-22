"""Game API (see cases/API_HANDBOOK.md) and public leaderboard API."""

import os

import requests
from dotenv import load_dotenv

from c2f.models import Submission

load_dotenv()
BASE_URL = "https://c2f.public.quantco.cloud"
LEADERBOARD = f"{BASE_URL}/leaderboard/api"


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
    r = requests.put(
        f"{BASE_URL}/api/games/{game_id}/submissions", json=payload, headers=_headers(), timeout=10
    )
    r.raise_for_status()
    return r.json()


def transactions(game_id: int, team: str) -> list[dict]:
    r = requests.get(
        f"{LEADERBOARD}/transactions", params={"game_id": game_id, "team": team}, timeout=10
    )
    r.raise_for_status()
    return r.json()["items"]
