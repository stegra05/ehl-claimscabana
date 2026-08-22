import pymupdf

from c2f import invoice

COLS = {"POS.": 51, "DESCRIPTION": 84, "AMOUNT": 380, "UNIT": 430, "TOTAL": 515}


def build(tmp_path, rows):
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((45, 250), "ITEMS")
    for text, x in COLS.items():
        page.insert_text((x, 272), text)
    y = 295
    for row in rows:
        for cell, x in zip(row, COLS.values(), strict=False):
            if cell:
                page.insert_text((x, y), cell)
        y += 14
    page.insert_text((45, 820), "Created on 21 Aug 2026")
    path = tmp_path / "invoices.pdf"
    doc.save(path)
    return path


def test_parses_case0_layout(tmp_path):
    pdf = build(tmp_path, [("1", "New Bike", "1", "unit", "")])
    items = invoice.parse(pdf)
    assert len(items) == 1
    assert (items[0].position, items[0].description, items[0].quantity, items[0].unit) == (
        1,
        "New Bike",
        1.0,
        "unit",
    )


def test_wrapped_description_german_number_and_footer(tmp_path):
    pdf = build(
        tmp_path,
        [
            ("1", "Laminat verlegen inkl.", "25,5", "m2", ""),
            ("", "Trittschalldaemmung", "", "", ""),
            ("2", "Anfahrt", "1.250,00", "km", ""),
        ],
    )
    items = invoice.parse(pdf)
    assert [i.position for i in items] == [1, 2]
    assert items[0].description == "Laminat verlegen inkl. Trittschalldaemmung"
    assert items[0].quantity == 25.5 and items[1].quantity == 1250.0


def test_allows_gap_in_printed_positions(tmp_path):
    pdf = build(
        tmp_path,
        [
            ("10", "First item", "1", "pcs", ""),
            ("12", "Second item", "2", "pcs", ""),
        ],
    )
    items = invoice.parse(pdf)
    assert [i.position for i in items] == [10, 12]


def test_real_case0_if_present():
    from pathlib import Path

    pdf = Path("out/case_00/files/invoices.pdf")
    if pdf.exists():
        items = invoice.parse(pdf)
        assert [(i.position, i.description, i.quantity, i.unit) for i in items] == [
            (1, "New Bike", 1.0, "unit")
        ]
