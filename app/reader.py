"""Reads the numbers out of a PDF and remembers where each one was printed.

Works on PDFs with selectable text and ruled boxes, like the samples.
Anything it can't find stays missing, so the rules report "could not check"
instead of guessing.
"""
import io
import re
from decimal import Decimal, InvalidOperation

import pdfplumber

MAX_PAGES = 10

TITLES = {
    "invoice": ("commercial invoice", "tax invoice", "export invoice"),
    "packing": ("packing list",),
    "bl": ("bill of lading",),
}

LABELS = {
    "cartons": ("total cartons", "no. of packages", "number of packages", "total packages", "no. of cartons", "no of cartons", "no of packages", "cartons", "ctns"),
    "quantity": ("total quantity", "total qty", "total pcs", "total pieces"),
    "net_weight": ("total net weight", "net weight", "total net wt", "net wt"),
    "gross_weight": ("total gross weight", "gross weight", "total gross wt", "gross wt"),
    "volume": ("total measurement", "measurement", "total cbm", "total volume", "cbm"),
}

COLUMNS = {
    "style": ("style", "style no", "style no.", "style number", "item", "item no", "item code", "article", "article no", "sku"),
    "cartons": ("cartons", "ctns", "no of cartons", "no. of cartons", "total cartons"),
    "per_carton": ("pcs / carton", "pcs/carton", "pcs per carton", "pcs/ctn", "pcs / ctn", "pcs per ctn", "pieces per carton", "qty per carton"),
    "quantity": ("quantity (pcs)", "quantity", "qty", "qty (pcs)", "total qty", "total quantity", "total pcs", "pcs"),
    "net_weight": ("net weight (kgs)", "net weight", "n.w. (kgs)", "n.w", "net wt", "total net weight", "total net wt"),
    "gross_weight": ("gross weight (kgs)", "gross weight", "g.w. (kgs)", "g.w", "gross wt", "total gross weight", "total gross wt"),
}

# A number is only accepted with the unit we expect, so pounds or tonnes are never read as kilos.
UNITS = {
    "cartons": r"(cartons?|ctns?|packages?|pkgs?)?",
    "per_carton": r"(pcs|pieces)?",
    "quantity": r"(pcs|pieces)?",
    "net_weight": r"(kgs?|kilograms?)?",
    "gross_weight": r"(kgs?|kilograms?)?",
    "volume": r"(cbm|m3)?",
}
WHOLE = ("cartons", "per_carton", "quantity")


class ReadError(ValueError):
    """The file can't be used. The message is shown to the user."""


def _clean(text):
    return re.sub(r"\s+", " ", text or "").strip().lower().rstrip(":")


def parse_number(text, field):
    """Return a Decimal, or None when the text isn't clearly one number in the expected unit."""
    match = re.fullmatch(rf"(\d{{1,3}}(?:,\d{{3}})+|\d+)(\.\d+)?\s*{UNITS[field]}\.?", _clean(text))
    if not match:
        return None
    try:
        value = Decimal(match[1].replace(",", "") + (match[2] or ""))
    except InvalidOperation:
        return None
    if field in WHOLE and value != value.to_integral_value():
        return None
    return value


def _lookup(text, names):
    text = _clean(text)
    return next((field for field, aliases in names.items() if text in aliases), None)


def add_field(doc, field, found):
    previous = doc["fields"].get(field)
    if previous is None:
        doc["fields"][field] = found
    elif previous["value"] != found["value"]:
        # Two different totals in one document: don't pick one silently.
        previous["value"] = None
        previous["raw"] = f"{previous['raw']} / {found['raw']}"


def _field(field, raw, page_no, page, box):
    x0, top, x1, bottom = box
    return {
        "value": parse_number(raw, field),
        "raw": " ".join(raw.split()),
        "page": page_no,
        # Fractions of the page, so the screen can draw the box at any size.
        "box": [round(float(v), 5) for v in (x0 / page.width, top / page.height, x1 / page.width, bottom / page.height)],
    }


def _read_table(table, page, page_no, doc):
    rows = table.extract()
    columns = [_lookup(cell, COLUMNS) for cell in rows[0]]
    if "style" in columns and "quantity" in columns:
        for row, cells in zip(table.rows[1:], rows[1:]):
            line = {"style": None}
            for column, box, text in zip(columns, row.cells, cells):
                if column == "style":
                    line["style"] = " ".join((text or "").split())
                elif column and box and text:
                    line[column] = _field(column, text, page_no, page, box)
            if line["style"]:
                doc["lines"].append(line)
        return
    for row, cells in zip(table.rows, rows):
        for box, text in zip(row.cells, cells):
            label, _, value = (text or "").partition("\n")
            field = _lookup(label, LABELS)
            if not (field and value and box):
                continue
            add_field(doc, field, _field(field, value, page_no, page, box))


def read_pdf(data):
    try:
        pdf = pdfplumber.open(io.BytesIO(data))
        pages = pdf.pages
    except Exception as exc:
        raise ReadError("This file could not be opened. Use a PDF or an Excel file.") from exc
    with pdf:
        if not pages:
            raise ReadError("This PDF has no pages.")
        if len(pages) > MAX_PAGES:
            raise ReadError(f"This PDF has more than {MAX_PAGES} pages.")
        try:
            texts = [page.extract_text() or "" for page in pages]
            if not "".join(texts).strip():
                raise ReadError("This looks like a scan or photo. This version only reads PDFs with selectable text.")
            # The title is at the top, so ignore mentions of other documents further down.
            top = _clean(" ".join(texts[0].splitlines()[:6]))
            kinds = [kind for kind, names in TITLES.items() if any(name in top for name in names)]
            if len(kinds) != 1:
                raise ReadError("Could not tell if this is an invoice, packing list or bill of lading.")
            doc = {"kind": kinds[0], "fields": {}, "lines": []}
            for number, page in enumerate(pages):
                for table in page.find_tables():
                    if table.rows:
                        _read_table(table, page, number, doc)
            return doc
        except ReadError:
            raise
        except Exception as exc:
            raise ReadError("This PDF could not be read.") from exc


def page_images(data, resolution=150):
    """PNG bytes for each page."""
    images = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for page in pdf.pages[:MAX_PAGES]:
            buffer = io.BytesIO()
            page.to_image(resolution=resolution).original.save(buffer, format="PNG", optimize=True)
            images.append(buffer.getvalue())
    return images
