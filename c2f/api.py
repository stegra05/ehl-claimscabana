"""Game API: decryption key and submission.

The request and response shapes are a guess until API_HANDBOOK.md is available. Everything
that touches the wire lives here so only this file changes.
"""

import os

import requests
from dotenv import load_dotenv

from c2f.models import Submission

load_dotenv()
BASE_URL = os.environ.get("C2F_API_URL", "https://c2f.public.quantco.cloud")
LEADERBOARD = f"{BASE_URL}/leaderboard/api"


def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {os.environ['TEAM_API_KEY']}"}


def decryption_key(case_id: str) -> str:
    r = requests.get(f"{BASE_URL}/api/cases/{case_id}/key", headers=_headers(), timeout=10)
    r.raise_for_status()
    return r.json()["key"]


def submit(case_id: str, submissions: list[Submission]) -> dict:
    payload = {
        "case_id": case_id,
        "line_items": [
            {"line_item_index": s.position, "charge": s.charge, "limit": s.limit}
            for s in submissions
        ],
    }
    r = requests.post(f"{BASE_URL}/api/submit", json=payload, headers=_headers(), timeout=10)
    r.raise_for_status()
    return r.json()


def games() -> list[dict]:
    r = requests.get(f"{LEADERBOARD}/games", params={"page_size": 1000}, timeout=10)
    r.raise_for_status()
    return r.json()["items"]


def transactions(game_id: int, team: str) -> list[dict]:
    r = requests.get(
        f"{LEADERBOARD}/transactions", params={"game_id": game_id, "team": team}, timeout=10
    )
    r.raise_for_status()
    return r.json()["items"]
