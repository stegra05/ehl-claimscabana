"""Deterministic line-item parser for the generated invoice PDFs.

The ITEMS table has a header row (POS. / DESCRIPTION / AMOUNT / UNIT / TOTAL). Words are
assigned to columns by x position, rows are grouped by y, continuation lines (no POS.)
extend the previous description. Raises ValueError if the layout is not recognised.
"""

import re
from pathlib import Path

import pymupdf

from c2f.models import LineItem

HEADERS = {"POS": "pos", "DESCRIPTION": "desc", "AMOUNT": "qty", "UNIT": "unit", "TOTAL": "total"}
HEADERS |= {"MENGE": "qty", "EINHEIT": "unit", "BESCHREIBUNG": "desc", "GESAMT": "total"}


def parse(pdf: Path) -> list[LineItem]:
    items: list[LineItem] = []
    for page in pymupdf.open(pdf):
        items += _parse_page(page.get_text("words"), page.rect.height)
    positions = [i.position for i in items]
    if not items or any(b <= a for a, b in zip(positions, positions[1:], strict=False)):
        raise ValueError(f"unrecognised invoice table, positions {positions}")
    return items


def _parse_page(words: list, height: float) -> list[LineItem]:
    header = {}
    for x0, y0, _x1, _y1, text, *_ in words:
        key = HEADERS.get(text.upper().rstrip(".:"))
        if key and key not in header:
            header[key] = (x0, y0)
    if {"pos", "desc", "qty", "unit"} - header.keys():
        return []
    header_y = header["pos"][1]
    cols = sorted(header.items(), key=lambda kv: kv[1][0])
    bounds = [(name, x) for name, (x, _) in cols]

    def column(x: float) -> str:
        name = bounds[0][0]
        for n, x_start in bounds:
            if x >= x_start - 2:
                name = n
        return name

    rows: dict[int, dict[str, list[str]]] = {}
    for x0, y0, _x1, _y1, text, *_ in sorted(words, key=lambda w: (round(w[1]), w[0])):
        if y0 <= header_y + 2 or y0 > height * 0.93:
            continue
        rows.setdefault(round(y0), {}).setdefault(column(x0), []).append(text)

    items: list[LineItem] = []
    for _, cells in sorted(rows.items()):
        pos = " ".join(cells.get("pos", []))
        if re.fullmatch(r"\d+", pos):
            items.append(
                LineItem(
                    position=int(pos),
                    description=" ".join(cells.get("desc", [])),
                    quantity=_number(" ".join(cells.get("qty", []))),
                    unit=" ".join(cells.get("unit", [])),
                )
            )
        elif items and cells.get("desc"):
            items[-1].description += " " + " ".join(cells["desc"])
        else:
            break  # anything else below the table ends it
    return items


def _number(text: str) -> float:
    text = text.strip()
    if text in ("–", "-", "—", ""):
        return 0.0  # no quantity printed: the invoice lists the item without charging it
    if re.fullmatch(r"\d{1,3}(\.\d{3})+(,\d+)?", text) or ("," in text and "." not in text):
        text = text.replace(".", "").replace(",", ".")
    return float(text.replace(",", ""))
