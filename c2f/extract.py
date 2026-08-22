"""LLM call 1: invoice PDF -> ordered line items without prices."""

from pydantic import BaseModel

from c2f.llm import structured
from c2f.models import Case, LineItem

INSTRUCTIONS = """You extract line items from a German craftsman or car repair invoice.
Return every billable line item in exact document order, 0-based position, nothing else:
no headers, subtotals, VAT lines, totals, payment terms, or notes.
Rules:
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
    pages = [p for p in case.image_paths if "_pages" in p]
    result = structured(
        INSTRUCTIONS, f"Invoice text layer:\n{case.invoice_text}", Extraction, pages
    )
    items = result.items
    for i, item in enumerate(items):
        item.position = i
    return items
