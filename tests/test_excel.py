"""Run: python -m unittest discover tests"""
import io
import unittest
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient
from openpyxl import Workbook

from app import samples
from app.main import app
from app.reader import ReadError
from app.rules import check, show
from app.sheets import NO_RESULT, read_excel

client = TestClient(app)
HEADER = ["Style", "Cartons", "PCS/CTN", "Qty", "Net Weight (KGS)", "Gross Weight (KGS)"]
A, B = ["KT-101", 120, 50, 6000, 1080, 1224], ["WS-220", 100, 24, 2400, 1104, 1224]
TOTAL = ["Total", 220, None, 8400, 2184, 2448]


def workbook(*sheets, edit=None):
    book = Workbook()
    book.remove(book.active)
    for name, rows in sheets:
        ws = book.create_sheet(name)
        for row in rows:
            ws.append(row)
    if edit:
        edit(book)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def packing(rows, name="Packing List", edit=None):
    papers, _ = read_excel(workbook((name, rows), edit=edit))
    return papers[0][0]


def values(doc):
    return {k: v["value"] for k, v in doc["fields"].items()}


def statuses(doc):
    return {r["rule"]: r["status"] for r in check({"packing": doc})}


class Layouts(unittest.TestCase):
    def test_totals_row_under_the_table(self):
        doc = packing([["PACKING LIST"], HEADER, A, B, TOTAL])
        self.assertEqual(values(doc), {"cartons": 220, "quantity": 8400, "net_weight": 2184, "gross_weight": 2448})
        self.assertEqual([l["style"] for l in doc["lines"]], ["KT-101", "WS-220"])
        self.assertEqual(doc["fields"]["cartons"]["cell"], [5, 2])

    def test_labels_beside_below_and_in_the_same_cell(self):
        doc = packing([["PACKING LIST"], ["Total Cartons", None, 220], ["Total Net Weight: 2,184.00 KGS"],
                       ["Total Quantity", "Total Gross Weight (KGS)"], [8400, 2448]])
        self.assertEqual(values(doc), {"cartons": 220, "net_weight": 2184, "quantity": 8400, "gross_weight": 2448})

    def test_kind_from_sheet_name_and_not_from_invoice_number(self):
        self.assertEqual(packing([["Commercial Invoice No", "X1"], HEADER, A], name="PL")["kind"], "packing")

    def test_merged_style_covers_its_rows(self):
        doc = packing([["PACKING LIST"], HEADER, A, [None, 10, 50, 500, 90, 102]],
                      edit=lambda b: b.worksheets[0].merge_cells("A3:A4"))
        self.assertEqual([l["style"] for l in doc["lines"]], ["KT-101", "KT-101"])

    def test_old_xls_format(self):
        papers, _ = read_excel((Path(__file__).parent / "files" / "old-format.xls").read_bytes())
        doc = papers[0][0]
        self.assertEqual(values(doc)["gross_weight"], 2448)
        self.assertNotIn("error", statuses(doc).values())


class NeverGuess(unittest.TestCase):
    def test_pounds_are_not_read_as_kilos(self):
        doc = packing([["PACKING LIST"], ["Total Gross Weight (LBS)", 5397], ["Total Net Weight", 4815]],
                      edit=lambda b: setattr(b.worksheets[0]["B3"], "number_format", '0 "LBS"'))
        self.assertNotIn("gross_weight", doc["fields"])
        self.assertIsNone(doc["fields"]["net_weight"]["value"])

    def test_formula_without_a_saved_result(self):
        doc = packing([["PACKING LIST"], HEADER, A, B, ["Total", "=SUM(B3:B4)", None, 8400, 2184, 2448]])
        self.assertEqual(doc["fields"]["cartons"]["raw"], NO_RESULT)
        self.assertEqual(statuses(doc)["sum:packing:cartons"], "unknown")

    def test_line_without_a_style_is_not_guessed(self):
        doc = packing([["PACKING LIST"], HEADER, A, B, [None, 220, None, 8400, 2184, 2448]])
        self.assertNotIn("error", statuses(doc).values())
        self.assertEqual(statuses(doc)["carton-maths:3"], "unknown")

    def test_two_different_totals(self):
        doc = packing([["PACKING LIST"], HEADER, A, B, TOTAL, ["Total Cartons", 221]])
        self.assertIsNone(doc["fields"]["cartons"]["value"])

    def test_hidden_decimals_are_shown(self):
        self.assertEqual(show(Decimal("2447.996"), "gross_weight"), "2,447.996 kg")
        self.assertEqual(show(Decimal("2448"), "gross_weight"), "2,448.00 kg")

    def test_float_noise_is_not_a_difference(self):
        doc = packing([["PACKING LIST"], ["Total Gross Weight", 0.1 + 0.2]])
        self.assertEqual(doc["fields"]["gross_weight"]["value"], Decimal("0.3"))

    def test_bad_files(self):
        for data in (b"PK broken", b"\xd0\xcf\x11\xe0 broken", workbook(("Notes", [["hello"]])),
                     workbook(("S", [["Commercial Invoice cum Packing List"]])),
                     workbook(("Packing List", [["x"]]), edit=lambda b: b.worksheets[0].cell(5000, 1, "far away"))):
            with self.assertRaises(ReadError):
                read_excel(data)


class Web(unittest.TestCase):
    def test_sample_mixes_excel_and_pdf(self):
        body = client.get("/api/samples/4-excel-and-pdf").json()
        self.assertEqual([r["rule"] for r in body["results"] if r["status"] != "pass"], ["cartons:packing-bl"])
        self.assertIn("table", body["documents"]["packing"])
        self.assertIn("pages", body["documents"]["bl"])

    def test_one_workbook_with_extra_and_repeated_sheets(self):
        rows = [["PACKING LIST"], HEADER, A, B, TOTAL]
        data = workbook(("Packing List", rows), ("Copy", rows), ("Bank details", [["Account"]]))
        body = client.post("/api/check", files=[("files", ("book.xlsx", data))]).json()
        self.assertIn("already a packing list", body["file_problems"][0]["message"])
        self.assertEqual(body["skipped_sheets"], ["Bank details (book.xlsx)"])


if __name__ == "__main__":
    unittest.main()
