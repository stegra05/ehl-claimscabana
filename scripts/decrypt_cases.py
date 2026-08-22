#!/usr/bin/env python3
"""Decrypt every released case zip in cases/cases/ into a sibling folder.

Fetches the game list, skips games that haven't started yet (key endpoint 403s
until start_time) and cases already decrypted. Needs TEAM_API_KEY (.env or env)
and 7z on PATH.

Also renders each invoice page to <case>/_pages/pageN.png so nothing has to
rasterise the PDF again later.

  uv run python scripts/decrypt_cases.py [--force]
"""

import argparse
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from c2f.case import render_pages  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
CASES_DIR = ROOT / "cases" / "cases"
BASE_URL = "https://c2f.public.quantco.cloud"


def load_env() -> dict[str, str]:
    env: dict[str, str] = {}
    path = ROOT / ".env"
    if path.exists():
        for line in path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()
    return env


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--force", action="store_true", help="re-decrypt even if the folder exists")
    args = p.parse_args()

    env = load_env()
    api_key = env.get("TEAM_API_KEY")
    if not api_key:
        sys.exit("TEAM_API_KEY not set in .env or environment")
    headers = {"X-API-Key": api_key}

    r = requests.get(f"{BASE_URL}/api/games/list", headers=headers, timeout=10)
    r.raise_for_status()
    games = r.json()
    now = datetime.now(UTC)

    decrypted, skipped, not_released, missing_zip, failed = [], [], [], [], []
    for game in sorted(games, key=lambda g: g["id"]):
        game_id = game["id"]
        start = datetime.fromisoformat(game["start_time"])
        if start > now:
            not_released.append(game_id)
            continue
        zip_path = CASES_DIR / f"case_{game_id:02d}.zip"
        out_dir = CASES_DIR / f"case_{game_id:02d}"
        if not zip_path.exists():
            missing_zip.append(game_id)
            continue
        if out_dir.exists() and not args.force:
            skipped.append(game_id)
            continue
        try:
            kr = requests.get(f"{BASE_URL}/api/games/{game_id}/key", headers=headers, timeout=10)
            kr.raise_for_status()
            key = kr.json()["decryption_key"]
            out_dir.mkdir(parents=True, exist_ok=True)
            result = subprocess.run(
                ["7z", "x", "-y", f"-p{key}", f"-o{out_dir}", str(zip_path)],
                capture_output=True,
                text=True,
            )
            if result.returncode != 0:
                raise RuntimeError(result.stderr or result.stdout)
            pages = render_pages(out_dir)
            decrypted.append(game_id)
            print(f"game {game_id}: decrypted into {out_dir}, rendered {len(pages)} pages")
        except Exception as e:
            failed.append(game_id)
            print(f"game {game_id}: FAILED ({e})")

    print(
        f"\ndecrypted {len(decrypted)}, skipped (already done) {len(skipped)}, "
        f"not released yet {len(not_released)}, missing zip {len(missing_zip)}, "
        f"failed {len(failed)}"
    )
    if failed:
        print(f"failed games: {failed}")


if __name__ == "__main__":
    main()
