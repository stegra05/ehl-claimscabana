"""Paginated client for the leaderboard's transactions endpoint.

Found via browser DevTools, not in docs/API_HANDBOOK.md — undocumented, could change without
notice. Handled defensively: a non-200 or a response missing the expected fields raises
TransactionsError rather than crashing on a KeyError deep in the ingestion loop, or silently
treating malformed data as empty.

TEAM is hardcoded on purpose. Querying with any other team name would pull transactions that
don't involve us, which is a different (and not OK) use of this endpoint than pulling our own
results — see AGENTS.md task notes. Never turn this into a parameter or read it from the
environment.

Auth: unconfirmed against this specific endpoint per the original handover doc, but
c2f/api.py's leaderboard calls (transactions, games, performance, standings) already hit the
same endpoint with no auth header and have worked across two real games — see
docs/eval_pipeline_handover.md §6. Default here is "none" for that reason, but kept pluggable
(EVAL_AUTH_MODE=api_key, reusing TEAM_API_KEY) in case that changes.

Dry-run mode replays saved JSON fixtures instead of calling the live endpoint, for testing
without depending on the auth question being settled.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import requests
from dotenv import load_dotenv

from c2f.api import LEADERBOARD

load_dotenv()

TEAM = "Codacabana"
PAGE_SIZE = 100
# Bounds the pagination loop: a server that ignored `page` and omitted `total_pages` would
# otherwise re-serve page 1 forever. 200 pages is 20k rows, far above any real game.
MAX_PAGES = 200
DEFAULT_FIXTURE_DIR = Path(__file__).resolve().parent.parent / "tests" / "fixtures"
_EXPECTED_ROW_KEYS = {"issuer", "reviewer", "line_item_index", "accepted", "amount"}


class TransactionsError(RuntimeError):
    """Non-200 response, or a response that doesn't match the expected schema."""


def _auth_headers() -> dict[str, str]:
    mode = os.environ.get("EVAL_AUTH_MODE") or (
        "api_key" if os.environ.get("TEAM_API_KEY") else "none"
    )
    if mode == "none":
        return {}
    if mode == "api_key":
        return {"X-API-Key": os.environ["TEAM_API_KEY"]}
    raise ValueError(f"unknown EVAL_AUTH_MODE {mode!r}, expected 'none' or 'api_key'")


def _validate_page(data: Any, game_id: int, page: int) -> dict:
    if not isinstance(data, dict) or "items" not in data:
        raise TransactionsError(
            f"game {game_id} page {page}: unexpected schema, missing 'items': {data!r:.300}"
        )
    items = data["items"]
    if not isinstance(items, list):
        raise TransactionsError(
            f"game {game_id} page {page}: 'items' is not a list: {items!r:.300}"
        )
    for row in items:
        if not isinstance(row, dict) or not _EXPECTED_ROW_KEYS.issubset(row):
            raise TransactionsError(
                f"game {game_id} page {page}: row missing expected fields "
                f"{_EXPECTED_ROW_KEYS}: {row!r:.300}"
            )
    return data


def _fetch_page(game_id: int, page: int) -> dict:
    r = requests.get(
        f"{LEADERBOARD}/transactions",
        params={"game_id": game_id, "team": TEAM, "page": page, "page_size": PAGE_SIZE},
        headers=_auth_headers(),
        timeout=10,
    )
    if r.status_code != 200:
        raise TransactionsError(
            f"game {game_id} page {page}: HTTP {r.status_code}: {r.text[:300]!r}"
        )
    try:
        data = r.json()
    except ValueError as e:
        raise TransactionsError(f"game {game_id} page {page}: invalid JSON: {e}") from e
    return _validate_page(data, game_id, page)


def _fetch_page_dry_run(fixture_dir: Path, game_id: int, page: int) -> dict | None:
    path = fixture_dir / f"transactions_game{game_id}_page{page}.json"
    if not path.exists():
        return None

    return _validate_page(json.loads(path.read_text()), game_id, page)


def fetch_transactions(
    game_id: int, dry_run: bool = False, fixture_dir: Path = DEFAULT_FIXTURE_DIR
) -> list[dict]:
    """All transaction rows for game_id, our team only (TEAM is hardcoded, see module docstring).

    Paginates fully: stops when page >= total_pages, or a page returns fewer than page_size
    items, whichever comes first, and raises past MAX_PAGES. In dry_run mode reads
    fixture_dir/transactions_game{game_id}_page{n}.json instead of calling the live endpoint,
    stopping at the first missing page file.
    """
    items: list[dict] = []
    page = 1
    while True:
        if dry_run:
            data = _fetch_page_dry_run(fixture_dir, game_id, page)
            if data is None:
                break
        else:
            data = _fetch_page(game_id, page)
        page_items = data["items"]
        items.extend(page_items)
        total_pages = data.get("total_pages")
        if total_pages is not None and page >= total_pages:
            break
        if len(page_items) < data.get("page_size", PAGE_SIZE):
            break
        page += 1
        if page > MAX_PAGES:
            raise TransactionsError(
                f"game {game_id}: still paginating past page {MAX_PAGES}, refusing to loop"
            )
    return items
