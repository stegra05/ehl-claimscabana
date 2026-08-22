"""Line items from the invoice: deterministic table parser first, LLM only as fallback."""

from pathlib import Path

from pydantic import BaseModel

from c2f import invoice
from c2f.llm import structured
from c2f.models import Case, LineItem

INSTRUCTIONS = """You extract line items from an invoice (English or German).
Return every line item of the ITEMS table in document order with the POS. number exactly as
printed (1-based). Nothing else: no headers, subtotals, VAT lines, totals, payment terms.
Rules:
- quantity is the AMOUNT/Menge column, unit the UNIT/Einheit column.
- quantity is a number; German formats like "1.234,56" mean 1234.56;
  "2 x 3 m" is quantity 6, unit m.
- flat-rate items (pauschal, Pauschale) have quantity 1 and unit "psch".
- keep the unit as written (Stk, h, m2, lfm, Tag, km, psch, ...).
- a line that wraps over two text lines is one item; keep the full description.
- if the text layer and the page image disagree, trust the image.
- do not invent prices, there are none."""


class Extraction(BaseModel):
    items: list[LineItem]


def extract(case: Case) -> list[LineItem]:
    try:
        return invoice.parse(Path(case.invoice_pdf))
    except (ValueError, StopIteration) as e:
        print(f"table parse failed ({e}), falling back to LLM")
    pages = [p for p in case.image_paths if "_pages" in p]
    result = structured(
        INSTRUCTIONS, f"Invoice text layer:\n{case.invoice_text}", Extraction, pages
    )
    items = sorted(result.items, key=lambda i: i.position)
    positions = [i.position for i in items]
    if not items or len(set(positions)) != len(positions) or any(p < 1 for p in positions):
        raise ValueError(f"unexpected positions {positions}")
    return items
