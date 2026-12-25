"""Creates the made-up shipment documents used by the demo.

Every company, address, vessel and number here is fictional.
Run: python -m app.samples
"""
import copy
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

OUT = Path(__file__).resolve().parent.parent / "samples"

SHIPPER = "Kaveri Loom Exports Pvt Ltd (fictional)\n14 Sample Mill Road, Tiruppur 641600, India"
BUYER = "Northmoor Apparel Ltd (fictional)\nUnit 7, Example Trade Park, Leicester, United Kingdom"

LABEL = ParagraphStyle("label", fontName="Helvetica", fontSize=7, leading=9, textColor=colors.HexColor("#555555"))
VALUE = ParagraphStyle("value", fontName="Helvetica", fontSize=9, leading=11)
TITLE = ParagraphStyle("title", fontName="Helvetica-Bold", fontSize=16, leading=20)
NOTE = ParagraphStyle("note", fontName="Helvetica-Oblique", fontSize=8, leading=10, textColor=colors.HexColor("#8a1c1c"))


def _pairs(rows):
    cells = [[[Paragraph(label, LABEL), Paragraph(str(value).replace("\n", "<br/>"), VALUE)]
              for label, value in row] for row in rows]
    table = Table(cells, colWidths=[523 / len(rows[0])] * len(rows[0]))
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.6, colors.grey), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    return table


def _items(header, rows, widths):
    table = Table([header] + rows, colWidths=widths)
    table.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.6, colors.grey),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e9edf2")),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("ALIGN", (2, 1), (-1, -1), "RIGHT"),
    ]))
    return table


def _save(path, title, blocks):
    story = [Paragraph(title, TITLE), Paragraph("SAMPLE DOCUMENT. All names and numbers are made up.", NOTE), Spacer(1, 10)]
    for block in blocks:
        story += [block, Spacer(1, 12)]
    path.parent.mkdir(parents=True, exist_ok=True)
    SimpleDocTemplate(str(path), pagesize=A4, leftMargin=36, rightMargin=36, topMargin=36, bottomMargin=36,
                      title=title, author="CleanLading demo", invariant=1).build(story)


def kg(value):
    return f"{value:,.2f} KGS"


BASE = {
    "invoice": {
        "no": "KLE/26-27/0418",
        "lines": [("KT-101", "Men's knitted T-shirts, 100% cotton", 6000, 3.10),
                  ("WS-220", "Men's woven shirts, 100% cotton", 2400, 6.40)],
        "total_qty": 8400, "cartons": 220, "net": 2184.00, "gross": 2448.00,
    },
    "packing": {
        # style, description, cartons, pcs per carton, quantity, net kg, gross kg
        "lines": [("KT-101", "Men's knitted T-shirts, 100% cotton", 120, 50, 6000, 1080.00, 1224.00),
                  ("WS-220", "Men's woven shirts, 100% cotton", 100, 24, 2400, 1104.00, 1224.00)],
        "cartons": 220, "qty": 8400, "net": 2184.00, "gross": 2448.00, "cbm": 14.300,
    },
    "bl": {"cartons": 220, "gross": 2448.00, "cbm": 14.300},
}


def _shipments():
    clean = copy.deepcopy(BASE)

    # One easy-to-miss mistake: 18 kg difference on the bill of lading.
    weight = copy.deepcopy(BASE)
    weight["bl"]["gross"] = 2466.00

    # Several mistakes of the kind that build up when documents are retyped.
    mixed = copy.deepcopy(BASE)
    mixed["packing"]["lines"][1] = ("WS-220", "Men's woven shirts, 100% cotton", 100, 24, 2350, 1104.00, 1224.00)
    mixed["packing"]["qty"] = 8350
    mixed["bl"]["cartons"] = 202
    mixed["bl"]["cbm"] = 13.400
    mixed["invoice"]["net"] = 2148.00
    return {"1-clean": clean, "2-weight-mismatch": weight, "3-several-mistakes": mixed}


def build_excel(out=OUT):
    """An invoice and packing list in one workbook, with a PDF bill of lading that has the wrong carton count."""
    folder = out / "4-excel-and-pdf"
    folder.mkdir(parents=True, exist_ok=True)
    inv, pack = BASE["invoice"], BASE["packing"]
    book = Workbook()
    sheets = [("Invoice", "COMMERCIAL INVOICE", ["Style No.", "Description", "Qty (PCS)", "Unit Price (GBP)", "Amount (GBP)"],
               [[s, d, q, p, round(q * p, 2)] for s, d, q, p in inv["lines"]],
               ["TOTAL", None, inv["total_qty"], None, round(sum(q * p for _, _, q, p in inv["lines"]), 2)],
               [("Total Cartons", inv["cartons"]), ("Total Net Weight (KGS)", inv["net"]), ("Total Gross Weight (KGS)", inv["gross"])]),
              ("Packing List", "PACKING LIST", ["Style No.", "Description", "Cartons", "PCS/CTN", "Qty (PCS)", "Net Wt (KGS)", "Gross Wt (KGS)"],
               [list(line) for line in pack["lines"]],
               ["TOTAL", None, pack["cartons"], None, pack["qty"], pack["net"], pack["gross"]],
               [("Total CBM", pack["cbm"])])]
    book.remove(book.active)
    for name, title, header, lines, total, labels in sheets:
        ws = book.create_sheet(name)
        rows = [[title], ["SAMPLE DOCUMENT. All names and numbers are made up."], [],
                ["Shipper / Exporter", SHIPPER.replace("\n", ", ")], ["Consignee", BUYER.replace("\n", ", ")],
                ["Invoice No", inv["no"]], [], header, *lines, total, [], *[list(pair) for pair in labels]]
        for row in rows:
            ws.append(row)
        ws["A1"].font = Font(bold=True, size=16)
        for cell in ws[8]:
            cell.font, cell.fill = Font(bold=True), PatternFill("solid", fgColor="E9EDF2")
        ws.column_dimensions["A"].width, ws.column_dimensions["B"].width = 26, 38
        for column in "CDEFG":
            ws.column_dimensions[column].width = 16
    book.save(folder / "invoice-and-packing-list.xlsx")
    _bill_of_lading(folder, {"cartons": 212, "gross": 2448.00, "cbm": 14.300})


def _bill_of_lading(folder, bl):
    _save(folder / "bill-of-lading.pdf", "BILL OF LADING", [
        _pairs([[("Shipper / Exporter", SHIPPER), ("Consignee", BUYER)],
                [("B/L No", "SAMPLE-BL-7731"), ("Vessel / Voyage", "MV EXAMPLE STAR / 012W")],
                [("Port of Loading", "Chennai, India"), ("Port of Discharge", "Felixstowe, United Kingdom")]]),
        _pairs([[("No. of Packages", f"{bl['cartons']} CARTONS"), ("Gross Weight", kg(bl["gross"])),
                 ("Measurement", f"{bl['cbm']:.3f} CBM")]]),
        _pairs([[("Description of Goods", "Men's knitted T-shirts and men's woven shirts, 100% cotton")]]),
    ])


def build(out=OUT):
    for name, data in _shipments().items():
        inv, pack, bl = data["invoice"], data["packing"], data["bl"]
        parties = [[("Shipper / Exporter", SHIPPER), ("Consignee", BUYER)]]

        _save(out / name / "commercial-invoice.pdf", "COMMERCIAL INVOICE", [
            _pairs(parties + [[("Invoice No", inv["no"]), ("Invoice Date", "05 Jan 2027")]]),
            _items(["Style", "Description", "Quantity (PCS)", "Unit Price (GBP)", "Amount (GBP)"],
                   [[s, d, f"{q:,}", f"{p:.2f}", f"{q * p:,.2f}"] for s, d, q, p in inv["lines"]],
                   [60, 218, 80, 85, 80]),
            _pairs([[("Total Quantity", f"{inv['total_qty']:,} PCS"), ("Total Cartons", inv["cartons"]),
                     ("Total Net Weight", kg(inv["net"])), ("Total Gross Weight", kg(inv["gross"]))]]),
        ])
        _save(out / name / "packing-list.pdf", "PACKING LIST", [
            _pairs(parties + [[("Invoice No", inv["no"]), ("Packing List Date", "05 Jan 2027")]]),
            _items(["Style", "Description", "Cartons", "PCS / Carton", "Quantity (PCS)", "Net Weight (KGS)", "Gross Weight (KGS)"],
                   [[s, d, c, p, f"{q:,}", f"{n:,.2f}", f"{g:,.2f}"] for s, d, c, p, q, n, g in pack["lines"]],
                   [46, 141, 42, 56, 68, 82, 88]),
            _pairs([[("Total Cartons", pack["cartons"]), ("Total Quantity", f"{pack['qty']:,} PCS"),
                     ("Total Net Weight", kg(pack["net"])), ("Total Gross Weight", kg(pack["gross"])),
                     ("Total Measurement", f"{pack['cbm']:.3f} CBM")]]),
        ])
        _bill_of_lading(out / name, bl)
    build_excel(out)


if __name__ == "__main__":
    build()
    print(f"Sample documents written to {OUT}")
