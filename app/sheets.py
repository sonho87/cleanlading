"""Reads Excel workbooks (.xlsx, .xlsm, .xls). One workbook can hold several papers, one per sheet.

Same rule as the PDF reader: anything unclear stays missing, so it is reported
as "could not check" and never guessed.
"""
import datetime
import io
import re
import zipfile
from decimal import Decimal

import openpyxl
import xlrd
from openpyxl.utils import get_column_letter

from .reader import COLUMNS, LABELS, TITLES, ReadError, _clean, add_field, parse_number

MAX_SHEETS, MAX_ROWS, MAX_COLS = 10, 2000, 60
MAX_UNPACKED = 60 * 1024 * 1024
TITLE_ROWS = 12
NO_RESULT = "formula without a saved result"

SHEET_TITLES = {
    "invoice": TITLES["invoice"] + ("invoice",),
    "packing": TITLES["packing"] + ("packing slip",),
    "bl": TITLES["bl"] + ("draft bill of lading", "bl", "b/l"),
}
# Units we accept in a heading, such as "Gross Weight (KGS)". Any other unit makes the heading unknown.
HEADING_UNITS = {"net_weight": "kgs?", "gross_weight": "kgs?", "quantity": "pcs|pieces", "volume": "cbm|m3", "cartons": "ctns?|cartons?"}


class Sheet:
    """Cells as text, keyed by (row, column), counted from 1."""

    def __init__(self, name, cells, merged):
        self.name, self.cells, self.merged = name, cells, merged
        if any(r > MAX_ROWS or c > MAX_COLS for r, c in cells):
            raise ReadError(f"Sheet '{name}' is too large. The limit is {MAX_ROWS} rows and {MAX_COLS} columns.")
        self.rows = {}
        for (r, c) in sorted(cells):
            self.rows.setdefault(r, []).append(c)


def _cell_text(value, number_format="General"):
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, (int, float, Decimal)):
        # 15 digits is what Excel itself keeps, so 0.1 + 0.2 reads as 0.3.
        text = format(Decimal(format(value, ".15g")), "f")
        if "." in text:
            text = text.rstrip("0").rstrip(".")
        # A unit can live in the number format, for example 0.00 "KGS". Keep it so pounds are never read as kilos.
        unit = " ".join(re.findall(r'"([^"]*)"', (number_format or "").split(";")[0])).strip()
        if "%" in (number_format or ""):
            unit = f"{unit} %".strip()
        return f"{text} {unit}".strip()
    if isinstance(value, datetime.datetime):
        return value.strftime("%d %b %Y")
    return str(value).strip()


def _open_xlsx(data):
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if sum(item.file_size for item in archive.infolist()) > MAX_UNPACKED:
                raise ReadError("This Excel file is too large.")
        values = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
        formulas = openpyxl.load_workbook(io.BytesIO(data))
    except ReadError:
        raise
    except Exception as exc:
        raise ReadError("This file could not be opened as an Excel file.") from exc
    sheets = []
    for ws in values.worksheets:
        if ws.sheet_state != "visible":
            continue
        cells = {}
        for key, cell in ws._cells.items():
            text = _cell_text(cell.value, cell.number_format)
            if not text and cell.value is None:
                original = formulas[ws.title]._cells.get(key)
                if original is not None and original.data_type == "f":
                    text = NO_RESULT
            if text:
                cells[key] = text
        merged = [(m.min_row, m.min_col, m.max_row, m.max_col) for m in ws.merged_cells.ranges]
        sheets.append(Sheet(ws.title, cells, merged))
    return sheets


def _open_xls(data):
    try:
        book = xlrd.open_workbook(file_contents=data, formatting_info=True, logfile=io.StringIO())
        sheets = []
        for ws in book.sheets():
            if ws.visibility:
                continue
            cells = {}
            for r in range(ws.nrows):
                for c in range(ws.ncols):
                    cell = ws.cell(r, c)
                    if cell.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK):
                        continue
                    if cell.ctype == xlrd.XL_CELL_DATE:
                        text = _cell_text(xlrd.xldate_as_datetime(cell.value, book.datemode))
                    elif cell.ctype == xlrd.XL_CELL_NUMBER:
                        text = _cell_text(cell.value, book.format_map[book.xf_list[cell.xf_index].format_key].format_str)
                    elif cell.ctype == xlrd.XL_CELL_ERROR:
                        text = xlrd.error_text_from_code.get(cell.value, "error")
                    else:
                        text = _cell_text(cell.value)
                    if text:
                        cells[r + 1, c + 1] = text
            merged = [(r0 + 1, c0 + 1, r1, c1) for r0, r1, c0, c1 in ws.merged_cells]
            sheets.append(Sheet(ws.name, cells, merged))
        return sheets
    except ReadError:
        raise
    except Exception as exc:
        raise ReadError("This Excel file could not be opened. If it has a password, remove it and try again.") from exc


def _kind(sheet):
    """Which paper a sheet is: from its title, or else from the name of the sheet."""
    def match(text):
        text = _clean(text)
        found = [k for k, names in SHEET_TITLES.items() for n in names
                 if re.match(rf"{re.escape(n)}\b(?!\s*(no|number|date|ref|#|:))", text)]
        if found and sum(any(n in text for n in names) for names in TITLES.values()) > 1:
            raise ReadError(f"Sheet '{sheet.name}' looks like two papers in one. Put each paper on its own sheet.")
        return found[0] if found else None

    for row in [r for r in sheet.rows if r <= TITLE_ROWS]:
        for column in sheet.rows[row]:
            kind = match(sheet.cells[row, column])
            if kind:
                return kind
    return match(sheet.name) or ("packing" if _clean(sheet.name) == "pl" else None)


def _heading(text, names):
    """Match a heading, with or without a unit in brackets."""
    text = _clean(text).rstrip(".:")
    for field, aliases in names.items():
        unit = HEADING_UNITS.get(field)
        plain = re.sub(rf"\s*[(\[]?\s*(in\s+)?({unit})\.?\s*[)\]]?$", "", text) if unit and text not in aliases else text
        if text in aliases or plain in aliases:
            return field
    return None


def _found(field, text, row, column):
    return {"value": parse_number(text, field), "raw": text, "page": 0, "box": None, "cell": [row, column]}


def _header_row(sheet):
    for row, columns in sheet.rows.items():
        fields = {}
        for column in columns:
            field = _heading(sheet.cells[row, column], COLUMNS)
            if field and field not in fields.values():
                fields[column] = field
        if "style" in fields.values() and "quantity" in fields.values():
            return row, fields
    return None, {}


def _merged_text(sheet, row, column):
    """The text of a merged cell that covers this one, for a style written once over several rows."""
    for r0, c0, r1, c1 in sheet.merged:
        if r0 <= row <= r1 and c0 <= column <= c1:
            return sheet.cells.get((r0, c0))
    return None


def _read_lines(sheet, doc):
    """Read the item table. Returns the rows it used."""
    header, fields = _header_row(sheet)
    if not header:
        return set()
    used = {header}
    style_column = next(c for c, f in fields.items() if f == "style")
    numbers = {c: f for c, f in fields.items() if f != "style"}
    for row in range(header + 1, max(sheet.rows) + 1):
        filled = {c: f for c, f in numbers.items() if (row, c) in sheet.cells}
        texts = [_clean(sheet.cells[row, c]) for c in sheet.rows.get(row, [])]
        if texts and re.match(r"(grand\s+)?totals?\b", texts[0]):
            used.add(row)
            for column, field in filled.items():
                if field in LABELS:
                    add_field(doc, field, _found(field, sheet.cells[row, column], row, column))
            break
        if not filled:
            if row not in sheet.rows:
                continue  # an empty row can sit above the totals
            if any(_heading(sheet.cells[row, c], LABELS) for c in sheet.rows[row]):
                break  # the totals block has started
            continue
        if any(_heading(sheet.cells[row, c], LABELS) for c in sheet.rows[row]):
            break
        if any(re.match(r"sub\s*-?\s*total", t) for t in texts):
            used.add(row)
            continue
        used.add(row)
        style = sheet.cells.get((row, style_column)) or _merged_text(sheet, row, style_column)
        line = {"style": style or None, "row": row}
        for column, field in filled.items():
            line[field] = _found(field, sheet.cells[row, column], row, column)
            if not style:
                line[field]["value"] = None  # could be a total or another style, so don't guess
        doc["lines"].append(line)
    return used


def _read_labels(sheet, doc, used):
    for (row, column), text in sheet.cells.items():
        if row in used:
            continue
        label, colon, rest = text.partition(":")
        field = _heading(label, LABELS)
        if not field:
            continue
        options = []
        if colon and rest.strip():
            options.append((rest.strip(), row, column))
        else:
            right = next((c for c in sheet.rows[row] if c > column), None)
            if right:
                options.append((sheet.cells[row, right], row, right))
            if (row + 1, column) in sheet.cells:
                options.append((sheet.cells[row + 1, column], row + 1, column))
        # Ignore neighbours that are clearly other labels.
        options = [o for o in options if re.search(r"\d", o[0]) or o[0] == NO_RESULT]
        if options:
            candidates = [_found(field, *o) for o in options]
            add_field(doc, field, next((c for c in candidates if c["value"] is not None), candidates[0]))


def _table(sheet):
    """The sheet as rows of text, for showing on screen."""
    rows = sorted(sheet.rows)
    width = max(c for _, c in sheet.cells)
    return {"sheet": sheet.name, "columns": [get_column_letter(c) for c in range(1, width + 1)],
            "rows": [{"n": r, "cells": [sheet.cells.get((r, c), "") for c in range(1, width + 1)]} for r in rows]}


def read_excel(data):
    """Returns (papers, names of sheets that were left out). Each paper is (doc, table)."""
    sheets = _open_xlsx(data) if data[:2] == b"PK" else _open_xls(data)
    if len(sheets) > MAX_SHEETS:
        raise ReadError(f"This Excel file has more than {MAX_SHEETS} sheets.")
    papers, skipped = [], []
    for sheet in sheets:
        if not sheet.cells:
            continue
        kind = _kind(sheet)
        if not kind:
            skipped.append(sheet.name)
            continue
        doc = {"kind": kind, "fields": {}, "lines": []}
        _read_labels(sheet, doc, _read_lines(sheet, doc))
        papers.append((doc, _table(sheet)))
    if not papers:
        raise ReadError("No invoice, packing list or bill of lading found. Put the title at the top of the sheet or in the sheet name.")
    return papers, skipped
