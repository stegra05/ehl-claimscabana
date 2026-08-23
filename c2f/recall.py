"""Attach the same expert's earlier verdicts to the line item they are about.

The invoice generator reuses its lines: 633 of the 1,132 reviewed items (56%) repeat a line an
earlier case already carried, and the amount the expert accepted for a repeated line barely moves
(median max/min of t_lo within a repeated group: 1.14). That makes the game log a price list
for roughly half of every new invoice, and a far better one than the voices' own guess:

  items with a match, measured on games 1 to 49 against t_lo
  retrieval (median of the 3 best earlier verdicts)   median |log| error 0.13, bias -0.01
  the shipped four-voice median                       median |log| error 0.23, bias +0.09

The block c2f/assess.py used to send instead was the last 40 verdict lines of 480, in
invoice order, with no link to the item being priced. In game 37 that left "Room dryer unit"
priced at 72 EUR off a per-day table row although the expert had paid 359 to 473 for the same
line in games 25 and 35.

Similarity is a Jaccard overlap of content words with digits stripped, so "Room drying 30 m²
(basement)" and "Room drying 25 m²" match. Below 0.7 the retrieved amount is worse than the
voices (measured: median |log| error 0.51 in the 0.5 to 0.7 band, 1.06 below 0.3), so weak
matches are dropped rather than shown; the threshold is flat between 0.6 and 0.8.

Only games before the current one are searched, which is what the live path sees anyway and
what keeps the offline bench honest.
"""

import json
import re
from dataclasses import dataclass
from statistics import median

from c2f.models import LineItem
from c2f.paths import games_path

K = 3  # verdicts shown per line item
THRESHOLD = 0.7  # minimum word overlap; below it the retrieved amount misleads
STOPWORDS = {
    "the",
    "and",
    "for",
    "incl",
    "inkl",
    "per",
    "der",
    "die",
    "das",
    "und",
    "von",
    "mit",
    "zur",
    "zum",
}
WORD = re.compile(r"[a-zäöüß]{3,}")
UNIT_ALIASES = {
    "h": "h",
    "hr": "h",
    "hrs": "h",
    "hour": "h",
    "hours": "h",
    "std": "h",
    "stunde": "h",
    "stunden": "h",
    "pcs": "pcs",
    "pc": "pcs",
    "piece": "pcs",
    "pieces": "pcs",
    "stk": "pcs",
    "stück": "pcs",
    "stueck": "pcs",
    "unit": "pcs",
    "units": "pcs",
    "m2": "m2",
    "m²": "m2",
    "qm": "m2",
    "sqm": "m2",
    "day": "day",
    "days": "day",
    "tag": "day",
    "tage": "day",
    "m": "m",
    "linear m": "m",
    "lfm": "m",
    "rm": "m",
    "flat rate": "flat",
    "psch": "flat",
    "pauschal": "flat",
    "pauschale": "flat",
}


def words(description: str) -> frozenset[str]:
    """Content words, lowercased, digits and punctuation dropped."""
    return frozenset(w for w in WORD.findall(description.lower()) if w not in STOPWORDS)


def overlap(a: frozenset[str], b: frozenset[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def unit_key(unit: str) -> str:
    """A conservative unit key. Empty and punctuation-only units are not scalable."""
    clean = " ".join(unit.strip().lower().split())
    if not any(c.isalnum() for c in clean):
        return ""
    return UNIT_ALIASES.get(clean, clean)


@dataclass(frozen=True)
class Verdict:
    """What the expert did to one earlier line item."""

    game: int
    description: str
    words: frozenset[str]
    quantity: float
    unit: str
    kind: str  # service (a rate that carries over) or goods (a value specific to the item)
    t_lo: float  # highest charge the expert paid, 0 if nobody was ever paid for it
    t_hi: float | None  # lowest charge rejected as excessive

    @property
    def paid(self) -> bool:
        return self.t_lo > 0

    def line(self, quantity: float, unit: str, amount: bool = True) -> str:
        """One prompt line, scaled from the earlier quantity to this invoice's.

        Without `amount` only the earlier claim outcome is stated: see `show_amount`.
        """
        comparable_unit = bool(unit_key(self.unit)) and unit_key(self.unit) == unit_key(unit)
        scale = (
            quantity / self.quantity if amount and comparable_unit and self.quantity > 0 else 1.0
        )
        same = abs(scale - 1.0) < 1e-9
        qty = f"{self.quantity:g} {self.unit}".strip()
        head = f'- "{self.description}" ({qty}, game {self.game}): '
        if not self.paid:
            if not amount:
                return (
                    f"{head}no fair charge was observed in that earlier claim; decide this "
                    "claim from its own policy and damage facts"
                )
            if not comparable_unit:
                return (
                    f"{head}no fair charge was observed, but the unit differs from this line; "
                    "the earlier rejected amount is not comparable"
                )
            bound = f"; its fair threshold was below {self.t_hi:.0f} EUR" if self.t_hi else ""
            if self.t_hi and not same:
                bound += f" ({self.t_hi * scale:.0f} EUR at this quantity)"
            return f"{head}no fair charge was observed in that earlier claim{bound}"
        if not amount:
            return (
                f"{head}a fair charge was paid, but the amount was specific to that item: "
                "price this one from the description of this claim"
            )
        if not comparable_unit:
            return (
                f"{head}a fair charge was paid, but the unit differs from this line; "
                "do not reuse or scale the earlier amount"
            )
        body = f"the expert paid {self.t_lo:.0f} EUR"
        if self.t_hi:
            body += f" and rejected {self.t_hi:.0f} EUR as excessive"
        if not same:
            body += f"; at this quantity the paid amount scales to {self.t_lo * scale:.0f} EUR"
            if self.t_hi:
                body += f" and the rejected amount to {self.t_hi * scale:.0f} EUR"
        return head + body


def corpus() -> list[Verdict]:
    """Every reviewed line item, oldest game first."""
    games = games_path()
    if not games.exists():
        return []
    out = []
    for line in games.read_text().splitlines():
        game = json.loads(line)
        for it in game["items"]:
            if it["t_lo"] <= 0 and not it["t_hi"]:
                continue  # no verdict of any kind: nothing to learn from it
            out.append(
                Verdict(
                    game=game["game_id"],
                    description=it["description"],
                    words=words(it["description"]),
                    quantity=it.get("quantity") or 1.0,
                    unit=it.get("unit") or "",
                    kind=it.get("kind") or "service",
                    t_lo=it["t_lo"],
                    t_hi=it["t_hi"],
                )
            )
    return sorted(out, key=lambda v: v.game)


def similar(item: LineItem, past: list[Verdict], k: int = K) -> list[Verdict]:
    """The k closest earlier verdicts on this line, most recent first among equals."""
    target = words(item.description)
    scored = [(overlap(target, v.words), v.game, v) for v in past]
    scored = [s for s in scored if s[0] >= THRESHOLD]
    scored.sort(key=lambda s: (-s[0], -s[1]))
    return [v for _, _, v in scored[:k]]


def show_amount(hits: list[Verdict]) -> bool:
    """Whether the amounts carry over to this line, or only the coverage fact does.

    A service line is a rate the expert applies again; a goods line is worth what that
    particular object was worth. One earlier goods verdict is therefore not a price: game 41
    charged 3000 EUR for "Compensation for robbery damage" because game 27 had that amount on
    the same wording, and the expert paid the field 11131. Two agreeing goods verdicts are a
    catalogue entry rather than a coincidence, and over the reviewed games none of those is off
    by more than a factor of two, against 6 of 19 for a single one.
    """
    goods = sum(h.kind == "goods" for h in hits) * 2 >= len(hits)
    return not goods or sum(h.paid for h in hits) >= 2


def evidence(items: list[LineItem], before: int | None = None, k: int = K) -> dict[int, list[str]]:
    """Prompt lines per invoice position, from games strictly before `before`."""
    past = [v for v in corpus() if before is None or v.game < before]
    if not past:
        return {}
    out = {}
    for item in items:
        hits = similar(item, past, k)
        if hits:
            amount = show_amount(hits)
            out[item.position] = [h.line(item.quantity, item.unit, amount) for h in hits]
    return out


def block(items: list[LineItem], before: int | None = None, k: int = K) -> str:
    """The evidence for a whole invoice, grouped under the position it belongs to."""
    found = evidence(items, before, k)
    if not found:
        return ""
    by_position = {i.position: i for i in items}
    parts = []
    for position, lines in sorted(found.items()):
        parts.append(f'POSITION {position} "{by_position[position].description}"')
        parts.extend(lines)
    return (
        "VERDICTS OF THE SAME EXPERT ON THE SAME INVOICE LINES IN EARLIER CLAIMS.\n"
        "These are settled price observations from earlier claims, per position. When units "
        "and scope match, they outrank the market price table and your own price sense. Scale "
        "both paid and rejected amounts only when the units are comparable. Coverage does not "
        "carry across claims: decide it from this claim's policy and damage description. 'No "
        "fair charge was observed' only bounds the earlier claim's threshold; it does not prove "
        "that either claim is uncovered.\n" + "\n".join(parts) + "\n\n"
    )


def coverage(before: int | None = None) -> None:
    """How much of each reviewed invoice the retrieval reaches (uv run python -m c2f.recall)."""
    games = [json.loads(line) for line in games_path().read_text().splitlines()]
    hits = usable = total = 0
    errors = []
    for game in games:
        items = [
            LineItem(
                position=it["position"],
                description=it["description"],
                quantity=it.get("quantity") or 1.0,
                unit=it.get("unit") or "",
            )
            for it in game["items"]
        ]
        past = [v for v in corpus() if v.game < game["game_id"]]
        for it, item in zip(game["items"], items, strict=True):
            total += 1
            found = similar(item, past)
            if not found:
                continue
            hits += 1
            amount = show_amount(found)
            paid = [
                f.t_lo / f.quantity * item.quantity
                for f in found
                if amount
                and f.paid
                and f.quantity > 0
                and unit_key(f.unit)
                and unit_key(f.unit) == unit_key(item.unit)
            ]
            if paid:
                usable += 1
            if paid and it["t_lo"] > 0:
                errors.append(abs(median(paid) / it["t_lo"] - 1))
    print(f"{hits}/{total} items ({hits / total:.0%}) carry at least one earlier verdict")
    print(f"{usable}/{total} items ({usable / total:.0%}) carry a reusable earlier amount")
    if errors:
        print(f"median relative error against t_lo on {len(errors)} of them: {median(errors):.0%}")


if __name__ == "__main__":
    coverage()
