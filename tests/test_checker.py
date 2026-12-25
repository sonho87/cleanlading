"""Run: python -m unittest discover tests"""
import copy
import io
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient
from reportlab.pdfgen import canvas

from app import samples
from app.main import app
from app.reader import parse_number, read_pdf
from app.rules import check

client = TestClient(app)


def load(name):
    return {doc["kind"]: doc for doc in
            (read_pdf(p.read_bytes()) for p in (samples.OUT / name).glob("*.pdf"))}


def problems(docs, status="error"):
    return {r["rule"] for r in check(docs) if r["status"] == status}


class Numbers(unittest.TestCase):
    def test_accepts_expected_units(self):
        self.assertEqual(parse_number("2,448.00 KGS", "gross_weight"), Decimal("2448"))
        self.assertEqual(parse_number("220 CARTONS", "cartons"), Decimal("220"))

    def test_refuses_to_guess(self):
        for text, field in [("2,448 LBS", "gross_weight"), ("2.448,00 KGS", "gross_weight"), ("22O", "cartons"),
                            ("220.5", "cartons"), ("1,20 KGS", "net_weight"), ("220 / 202", "cartons"), ("", "cartons")]:
            self.assertIsNone(parse_number(text, field), text)


class Samples(unittest.TestCase):
    def test_saved_samples_match_the_generator(self):
        with tempfile.TemporaryDirectory() as folder:
            samples.build(Path(folder))
            for fresh in Path(folder).glob("*/*.pdf"):
                self.assertEqual(fresh.read_bytes(), (samples.OUT / fresh.relative_to(folder)).read_bytes(), fresh)

    def test_clean_shipment_passes_every_check(self):
        self.assertEqual({r["status"] for r in check(load("1-clean"))}, {"pass"})

    def test_small_weight_difference_is_an_error(self):
        docs = load("2-weight-mismatch")
        self.assertEqual(problems(docs), {"gross_weight:packing-bl"})
        self.assertEqual(problems(docs, "unknown"), set())

    def test_several_mistakes_are_all_found_and_nothing_else(self):
        self.assertEqual(problems(load("3-several-mistakes")), {
            "net_weight:packing-invoice", "cartons:packing-bl", "quantity:packing-invoice",
            "volume:packing-bl", "style:WS-220", "carton-maths:2"})


class Rules(unittest.TestCase):
    def setUp(self):
        self.docs = load("1-clean")

    def test_one_hundredth_of_a_kilo_is_an_error(self):
        self.docs["bl"]["fields"]["gross_weight"]["value"] += Decimal("0.01")
        self.assertEqual(problems(self.docs), {"gross_weight:packing-bl"})

    def test_figures_match_the_message(self):
        self.docs["bl"]["fields"]["cartons"]["value"] = Decimal(202)
        result = next(r for r in check(self.docs) if r["status"] == "error")
        self.assertEqual([result["figures"][k]["number"] for k in ("a", "b", "gap")], ["220", "202", "18"])
        self.assertEqual(result["where"], "Packing list and bill of lading")

    def test_missing_document_is_never_a_pass(self):
        del self.docs["bl"]
        self.assertEqual(problems(self.docs, "unknown"), {"gross_weight:packing-bl", "cartons:packing-bl", "volume:packing-bl"})

    def test_unreadable_number_is_never_a_pass(self):
        self.docs["packing"]["fields"]["gross_weight"]["value"] = None
        self.assertEqual(problems(self.docs, "unknown"),
                         {"gross_weight:packing-bl", "gross_weight:packing-invoice", "sum:packing:gross_weight"})

    def test_line_total_mistake(self):
        self.docs["packing"]["lines"][0]["gross_weight"]["value"] -= 1
        self.assertEqual(problems(self.docs), {"sum:packing:gross_weight"})

    def test_missing_style(self):
        self.docs["invoice"]["lines"][1]["style"] = "WS-221"
        self.assertEqual(problems(self.docs), {"style:WS-220", "style:WS-221"})

    def test_style_split_over_two_lines_is_added_up(self):
        line = self.docs["packing"]["lines"][0]
        half = copy.deepcopy(line)
        for key in ("cartons", "quantity", "net_weight", "gross_weight"):
            line[key]["value"] /= 2
            half[key]["value"] /= 2
        self.docs["packing"]["lines"].append(half)
        self.assertEqual(problems(self.docs), set())

    def test_swapped_weights(self):
        for kind in ("packing", "invoice"):
            f = self.docs[kind]["fields"]
            f["net_weight"]["value"], f["gross_weight"]["value"] = f["gross_weight"]["value"], f["net_weight"]["value"]
        self.assertLessEqual({"net-gross:packing", "net-gross:invoice"}, problems(self.docs))


class Web(unittest.TestCase):
    def upload(self, *files):
        return client.post("/api/check", files=[("files", (n, d, "application/pdf")) for n, d in files])

    def test_upload_gives_the_same_result_as_the_sample(self):
        folder = samples.OUT / "3-several-mistakes"
        body = self.upload(*[(p.name, p.read_bytes()) for p in folder.glob("*.pdf")]).json()
        self.assertEqual(sum(r["status"] == "error" for r in body["results"]), 6)
        self.assertEqual(body["file_problems"], [])
        for result in body["results"]:
            for item in result["evidence"]:
                self.assertTrue(all(0 <= v <= 1 for v in item["box"]))
                self.assertIn(item["doc"], body["documents"])

    def test_bad_files_are_explained(self):
        blank = io.BytesIO()
        page = canvas.Canvas(blank)
        page.rect(50, 50, 100, 100)
        page.save()
        body = self.upload(("notes.pdf", b"not a pdf"), ("scan.pdf", blank.getvalue())).json()
        self.assertEqual(len(body["file_problems"]), 2)
        self.assertIn("scan", body["file_problems"][1]["message"])
        self.assertEqual(body["results"], [])

    def test_two_of_the_same_document(self):
        data = (samples.OUT / "1-clean" / "packing-list.pdf").read_bytes()
        body = self.upload(("a.pdf", data), ("b.pdf", data)).json()
        self.assertIn("already a packing list", body["file_problems"][0]["message"])

    def test_too_many_files_and_unknown_sample(self):
        self.assertEqual(self.upload(*[(f"{i}.pdf", b"x") for i in range(4)]).status_code, 400)
        self.assertEqual(client.get("/api/samples/nope").status_code, 404)


if __name__ == "__main__":
    unittest.main()
