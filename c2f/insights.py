"""Summarize out/runs.jsonl: latency and tokens per model and call, for model comparisons.

Run: uv run python -m c2f.insights
"""

import json
from collections import defaultdict
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
RUNS = Path("out/runs.jsonl") if Path("out/runs.jsonl").exists() else DATA / "runs.jsonl"


def main() -> None:
    if not RUNS.exists():
        print("No runs log found.")
        return
    agg: dict[tuple[str, str], dict[str, float]] = defaultdict(lambda: defaultdict(float))
    cases = 0
    for line in RUNS.read_text().splitlines():
        rec = json.loads(line)
        if "llm_calls" not in rec:
            continue
        cases += 1
        for c in rec["llm_calls"]:
            a = agg[(c["model"], c["label"])]
            a["n"] += 1
            for k in (
                "input_tokens",
                "cached_tokens",
                "output_tokens",
                "reasoning_tokens",
                "seconds",
            ):
                a[k] += c[k] or 0
    print(f"{cases} case runs")
    cols = ["input_tokens", "cached_tokens", "output_tokens", "reasoning_tokens", "seconds"]
    print(f"{'model':<16} {'call':<8} {'n':>3} " + " ".join(f"{c:>16}" for c in cols))
    for (model, label), a in sorted(agg.items()):
        n = a["n"]
        print(f"{model:<16} {label:<8} {n:>3.0f} " + " ".join(f"{a[c] / n:>16.1f}" for c in cols))


if __name__ == "__main__":
    main()
