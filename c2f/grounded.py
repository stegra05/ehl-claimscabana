"""Ground LLM price estimates in exact rows from the internal market catalogue.

The assessment voices may identify catalogue components, but they never provide the
component prices. This module validates every cited row against data/prices.csv, computes
the total in code, and produces a shadow blend only when at least two separate
catalogue-enabled voices agree. The live estimate remains unchanged until settled evidence
promotes the candidate.

The guard is deliberately narrow. A missing row, a disputed component selection, or an
extreme correction leaves the current LLM estimate unchanged. The candidate and its
provenance are still logged so future settlements can measure it before the guard is relaxed.
"""

import csv
import json
import math
import statistics
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, Field

PRICES = Path(__file__).resolve().parent.parent / "data" / "prices.csv"
MIN_VOICES = 2
MIN_CONFIDENCE = 0.7
MAX_LOG_CORRECTION = math.log(2.0)
BLEND_WEIGHT = 0.25
Z90 = 1.2816
OPEN_BRACKET_RATIO = 1.61


class CatalogComponent(BaseModel):
    """One exact catalogue row and the number of its units needed for this line item."""

    trade: str
    item: str
    unit: str
    quantity: float = Field(gt=0)
    confidence: float = Field(ge=0, le=1)


@dataclass(frozen=True)
class CatalogEntry:
    trade: str
    item: str
    unit: str
    low: float
    median: float
    high: float

    @property
    def key(self) -> tuple[str, str, str]:
        return normalise(self.trade), normalise(self.item), normalise_unit(self.unit)


@dataclass(frozen=True)
class VoiceQuote:
    low: float
    median: float
    high: float
    confidence: float
    sources: tuple[str, ...]


@dataclass(frozen=True)
class GroundedPrice:
    candidate_median: float | None
    supported_median: float | None
    sigma: float | None
    confidence: float
    sources: tuple[str, ...]
    used: bool
    reason: str


def normalise(value: str) -> str:
    ascii_value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    return " ".join(ascii_value.lower().replace("/", " ").split())


def normalise_unit(value: str) -> str:
    unit = normalise(value).replace("²", "2")
    aliases = {
        "h": "h",
        "hr": "h",
        "hrs": "h",
        "hour": "h",
        "hours": "h",
        "std": "h",
        "stk": "stk",
        "st": "stk",
        "pcs": "stk",
        "piece": "stk",
        "pieces": "stk",
        "flat rate": "stk",
        "psch": "stk",
        "pauschal": "stk",
        "m2": "m2",
        "qm": "m2",
        "sqm": "m2",
        "lfm": "lfm",
        "linear m": "lfm",
        "tag": "tag",
        "days": "tag",
    }
    return aliases.get(unit, unit)


@lru_cache(maxsize=1)
def catalogue() -> dict[tuple[str, str, str], CatalogEntry]:
    with PRICES.open(newline="") as source:
        rows = csv.DictReader(source)
        entries = [
            CatalogEntry(
                trade=row["trade"],
                item=row["item"],
                unit=row["unit"],
                low=float(row["low"]),
                median=float(row["median"]),
                high=float(row["high"]),
            )
            for row in rows
        ]
    return {entry.key: entry for entry in entries}


def quote_voice(components: list[CatalogComponent]) -> VoiceQuote | None:
    """Calculate one voice's component total, rejecting the whole voice on any unknown row."""
    if not components:
        return None
    entries = catalogue()
    low = median = high = 0.0
    sources = []
    confidences = []
    for component in components:
        key = (
            normalise(component.trade),
            normalise(component.item),
            normalise_unit(component.unit),
        )
        entry = entries.get(key)
        if entry is None:
            return None
        low += entry.low * component.quantity
        median += entry.median * component.quantity
        high += entry.high * component.quantity
        confidences.append(component.confidence)
        sources.append(f"{entry.trade}/{entry.item} {component.quantity:g} {entry.unit}")
    if median <= 0:
        return None
    return VoiceQuote(
        low=low,
        median=median,
        high=high,
        confidence=min(confidences),
        sources=tuple(sorted(sources)),
    )


def support_price(
    base_median: float,
    base_sigma: float,
    component_runs: list[list[CatalogComponent]],
) -> GroundedPrice:
    """Return a guarded catalogue-supported price and its evidence.

    The result may carry a candidate while ``used`` is false. That makes rejected evidence
    observable without allowing it to influence a live submission.
    """
    quotes = [quote for components in component_runs if (quote := quote_voice(components))]
    if not quotes:
        return GroundedPrice(None, None, None, 0.0, (), False, "no valid catalogue evidence")

    candidate = statistics.median(quote.median for quote in quotes)
    all_sources = tuple(dict.fromkeys(source for quote in quotes for source in quote.sources))
    groups: dict[tuple[str, ...], list[VoiceQuote]] = {}
    for quote in quotes:
        groups.setdefault(quote.sources, []).append(quote)
    consensus = max(groups.values(), key=len)
    sources = consensus[0].sources
    confidence = statistics.mean(quote.confidence for quote in consensus)
    low = statistics.median(quote.low for quote in consensus)
    high = statistics.median(quote.high for quote in consensus)
    catalog_sigma = (
        (math.log(high) - math.log(low)) / (2 * Z90) if low > 0 and high >= low else base_sigma
    )

    if base_median <= 0:
        return GroundedPrice(
            candidate, None, catalog_sigma, confidence, sources, False, "no base price"
        )
    if len(quotes) < MIN_VOICES:
        return GroundedPrice(
            candidate,
            None,
            catalog_sigma,
            confidence,
            sources,
            False,
            "fewer than two voices",
        )
    if len(consensus) < MIN_VOICES:
        return GroundedPrice(
            candidate,
            None,
            catalog_sigma,
            confidence,
            all_sources,
            False,
            "catalogue components disagree",
        )
    if confidence < MIN_CONFIDENCE:
        return GroundedPrice(
            candidate,
            None,
            catalog_sigma,
            confidence,
            sources,
            False,
            "catalogue confidence too low",
        )

    weight = BLEND_WEIGHT * confidence
    correction = max(
        -MAX_LOG_CORRECTION,
        min(MAX_LOG_CORRECTION, math.log(candidate / base_median)),
    )
    supported = math.exp(math.log(base_median) + weight * correction)
    return GroundedPrice(
        candidate,
        round(supported, 2),
        max(base_sigma, catalog_sigma),
        confidence,
        sources,
        True,
        f"{len(consensus)} matching voices, weight {weight:.2f}, candidate {candidate:.0f}",
    )


def _log_error(prediction: float, low: float, high: float | None) -> float:
    target = math.sqrt(low * (high or low * OPEN_BRACKET_RATIO))
    return abs(math.log(prediction / target))


def evaluate_history(path: Path) -> dict:
    """Compare logged LLM, catalogue, and shadow-blended medians after games settle."""
    rows = []
    if path.exists():
        for line in path.read_text().splitlines():
            game = json.loads(line)
            rows.extend(
                item
                for item in game["items"]
                if item.get("t_lo", 0) > 0
                and item.get("llm_median")
                and item.get("grounded_median")
                and item.get("grounded_supported_median")
                and item.get("grounded_eligible")
            )

    def metrics(key: str) -> dict:
        errors = [_log_error(item[key], item["t_lo"], item.get("t_hi")) for item in rows]
        return {
            "median_abs_log_error": round(statistics.median(errors), 4) if errors else None,
            "within_25pct": (
                round(sum(error <= math.log(1.25) for error in errors) / len(errors), 4)
                if errors
                else None
            ),
        }

    llm_errors = [_log_error(item["llm_median"], item["t_lo"], item.get("t_hi")) for item in rows]
    grounded_errors = [
        _log_error(item["grounded_median"], item["t_lo"], item.get("t_hi")) for item in rows
    ]
    return {
        "items": len(rows),
        "eligible": len(rows),
        "grounded_wins": sum(g < llm for g, llm in zip(grounded_errors, llm_errors, strict=True)),
        "llm_wins": sum(llm < g for g, llm in zip(grounded_errors, llm_errors, strict=True)),
        "llm": metrics("llm_median"),
        "grounded": metrics("grounded_median"),
        "blended": metrics("grounded_supported_median"),
    }


if __name__ == "__main__":
    from c2f.paths import games_path

    print(json.dumps(evaluate_history(games_path()), indent=2))
