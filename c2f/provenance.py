"""Reproducible identity for a live pricing decision, without recording secrets."""

from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def git_state(root: Path | None = None) -> dict:
    root = root or Path.cwd()

    def run(*args: str) -> str | None:
        try:
            result = subprocess.run(
                ["git", *args],
                cwd=root,
                check=True,
                capture_output=True,
                text=True,
                timeout=1,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        return result.stdout.strip()

    return {
        "sha": run("rev-parse", "HEAD"),
        "dirty": bool(run("status", "--porcelain", "--untracked-files=no")),
    }


def capture(
    *,
    text_inputs: dict[str, str],
    file_inputs: dict[str, Path],
    config: dict,
    history: dict,
    root: Path | None = None,
) -> dict:
    files = {
        name: {"path": str(path), "sha256": sha256_bytes(path.read_bytes())}
        for name, path in file_inputs.items()
    }
    texts = {name: sha256_bytes(value.encode()) for name, value in text_inputs.items()}
    return {
        "code": git_state(root),
        "inputs": {"texts": texts, "files": files},
        "config": config,
        "history": history,
    }
