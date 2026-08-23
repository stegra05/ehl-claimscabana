"""Retrieve strictly matching settled line items as a shadow price signal.

The matcher intentionally prefers no result over a loose semantic match. A comparable must
have the same normalized description and unit, come from an earlier game, and have a usable
settled price and quantity. The current LLM estimate remains live; the guarded blend is logged
and evaluated until enough prospective evidence supports promotion.
"""

import json
import math
import re
import statistics
import unicodedata
from dataclasses import dataclass

from c2f.models import LineItem
from c2f.paths import games_path

HI_RATIO = 1.61
BLEND_WEIGHT = 0.25
MAX_LOG_CORRECTION = math.log(2.0)


@dataclass(frozen=True)
class ComparablePrice:
    candidate_median: float | None
    supported_median: float | None
    count: int
    sources: tuple[str, ...]
    eligible: bool
    reason: str


def normalize_text(value: str) -> str:
    ascii_value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    return " ".join(re.findall(r"[a-z0-9]+", ascii_value.lower()))


def normalize_unit(value: str) -> str:
    unit = normalize_text(value.replace("²", "2"))
    aliases = {
        "hr": "h",
        "hrs": "h",
        "hour": "h",
        "hours": "h",
        "std": "h",
        "stunden": "h",
        "st": "stk",
        "pcs": "stk",
        "piece": "stk",
        "pieces": "stk",
        "units": "stk",
        "qm": "m2",
        "sqm": "m2",
        "flat rate": "psch",
        "pauschal": "psch",
        "lump sum": "psch",
        "days": "tag",
        "tage": "tag",
    }
    return aliases.get(unit, unit)


def observed_target(row: dict) -> float:
    """Midpoint of the field-proven interval, closing an open upper bound consistently."""
    low = float(row["t_lo"])
    high = float(row.get("t_hi") or low * HI_RATIO)
    return math.sqrt(low * high)


def _history(item: LineItem, before_game: int | None) -> list[tuple[float, str]]:
    path = games_path()
    if not path.exists() or item.quantity <= 0:
        return []
    wanted_key = normalize_text(item.description)
    wanted_unit = normalize_unit(item.unit)
    matches = []
    for line in path.read_text().splitlines():
        game = json.loads(line)
        game_id = int(game["game_id"])
        if before_game is not None and game_id >= before_game:
            continue
        for row in game["items"]:
            quantity = row.get("quantity") or 0
            if (
                row.get("t_lo", 0) <= 0
                or quantity <= 0
                or row.get("stated_value")
                or row.get("cap")
                or normalize_text(row.get("description", "")) != wanted_key
                or normalize_unit(row.get("unit") or "") != wanted_unit
            ):
                continue
            unit_price = observed_target(row) / quantity
            matches.append((unit_price, f"game {game_id} pos {row['position']}"))
    return matches


def support_price(
    base_median: float,
    item: LineItem,
    before_game: int | None = None,
) -> ComparablePrice:
    """Build a conservative shadow blend from prior exact comparables."""
    matches = _history(item, before_game)
    if base_median <= 0:
        return ComparablePrice(None, None, len(matches), (), False, "no base price")
    if not matches:
        return ComparablePrice(None, None, 0, (), False, "no exact prior comparable")

    candidate = statistics.median(price for price, _ in matches) * item.quantity
    confidence = min(1.0, len(matches) / 3.0)
    correction = max(
        -MAX_LOG_CORRECTION,
        min(MAX_LOG_CORRECTION, math.log(candidate / base_median)),
    )
    supported = math.exp(math.log(base_median) + BLEND_WEIGHT * confidence * correction)
    sources = tuple(source for _, source in matches)
    return ComparablePrice(
        round(candidate, 2),
        round(supported, 2),
        len(matches),
        sources,
        True,
        f"{len(matches)} exact prior comparables, weight {BLEND_WEIGHT * confidence:.2f}",
    )


def evaluate_history() -> dict:
    """Compare old and shadow medians with a strictly chronological replay."""
    path = games_path()
    rows = []
    if path.exists():
        for line in path.read_text().splitlines():
            game = json.loads(line)
            game_id = int(game["game_id"])
            for row in game["items"]:
                if (
                    row.get("t_lo", 0) <= 0
                    or not row.get("median")
                    or (row.get("quantity") or 0) <= 0
                    or row.get("stated_value")
                    or row.get("cap")
                ):
                    continue
                item = LineItem(
                    position=row["position"],
                    description=row["description"],
                    quantity=row["quantity"],
                    unit=row.get("unit") or "",
                )
                candidate = support_price(row["median"], item, before_game=game_id)
                if candidate.eligible:
                    target = observed_target(row)
                    rows.append(
                        {
                            "game": game_id,
                            "old": abs(math.log(row["median"] / target)),
                            "new": abs(math.log(candidate.supported_median / target)),
                        }
                    )

    def metrics(key: str) -> dict:
        errors = [row[key] for row in rows]
        return {
            "median_abs_log_error": round(statistics.median(errors), 4) if errors else None,
            "median_error_factor": round(math.exp(statistics.median(errors)), 4)
            if errors
            else None,
            "within_25pct": (
                round(sum(error <= math.log(1.25) for error in errors) / len(errors), 4)
                if errors
                else None
            ),
        }

    games = sorted({row["game"] for row in rows})
    result = {
        "eligible_items": len(rows),
        "affected_games": len(games),
        "comparable_wins": sum(row["new"] < row["old"] for row in rows),
        "old_wins": sum(row["old"] < row["new"] for row in rows),
        "game_wins": sum(
            sum(row["new"] - row["old"] for row in rows if row["game"] == game) < 0
            for game in games
        ),
        "old": metrics("old"),
        "comparable_blend": metrics("new"),
    }
    from c2f import backtest

    old_financial = backtest.evaluate(backtest.load())

    def use_shadow(item, estimate):
        if estimate.comparable_eligible and estimate.comparable_supported_median:
            return estimate.model_copy(update={"median": estimate.comparable_supported_median})
        return estimate

    shadow_financial = backtest.evaluate(backtest.load(), estimate_transform=use_shadow)
    deltas = {
        game: shadow_financial["per_game"].get(game, 0) - old_financial["per_game"].get(game, 0)
        for game in old_financial["per_game"]
    }
    affected = {game: delta for game, delta in deltas.items() if abs(delta) > 1e-9}
    result["financial_replay"] = {
        "old_net": round(old_financial["net"], 2),
        "comparable_blend_net": round(shadow_financial["net"], 2),
        "net_delta": round(shadow_financial["net"] - old_financial["net"], 2),
        "improved_games": sum(delta > 0 for delta in affected.values()),
        "worsened_games": sum(delta < 0 for delta in affected.values()),
        "worst_game_delta": round(min(affected.values()), 2) if affected else 0.0,
    }
    return result


if __name__ == "__main__":
    print(json.dumps(evaluate_history(), indent=2))
