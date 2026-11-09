import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.precheck import run
from scripts.reported_reduction_checks import direct_difference, extract_claims, rounded_match


class ReportedReductionChecksTests(unittest.TestCase):
    def test_claims_rounding_and_direct_difference(self):
        annex, claims = extract_claims(
            "reducing deforestation by 123 hectares during the\n2023–2024 period "
            "and by 128 hectares during the 2024–2025 period (Annex A.1)."
        )
        self.assertEqual(annex, "Annex A.1")
        self.assertEqual([c["amount_ha"] for c in claims], ["123", "128"])
        self.assertTrue(rounded_match(122.5, "123"))
        self.assertFalse(rounded_match(124.0572, "123"))
        self.assertTrue(rounded_match(128.0567, "128"))
        self.assertFalse(rounded_match(128.0567, "128.0"))
        self.assertTrue(direct_difference("=+$C$57-D57", "C57", "D57"))
        self.assertFalse(direct_difference("=D57-C57", "C57", "D57"))
        with self.assertRaises(ValueError):
            extract_claims("123 ha")

    def test_stored_alternative_and_reconstructed_cited_book_are_distinct(self):
        from openpyxl import Workbook
        try:
            import fitz
        except ImportError:
            self.skipTest("PyMuPDF is optional")

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            inputs = root / "input"
            inputs.mkdir()
            report = inputs / "mr.pdf"
            with fitz.open() as pdf:
                p = pdf.new_page()
                p.insert_text((30, 60), "reducing deforestation by 123 hectares during the 2023-2024 period (Annex A.1).")
                pdf.save(report)
            books = []
            for name, stored in [("pd.xlsx", 122.54), ("mr.xlsx", None)]:
                path = inputs / name
                wb = Workbook()
                wb.active.append([stored, 243.34, 120.8, 2024, 2025])
                wb.save(path)
                wb.close()
                books.append(path)
            manifest = root / "reported.json"
            candidates = [{"result_cell": "A1", "baseline_cell": "B1", "observed_cell": "C1",
                           "start_cell": "D1", "end_cell": "E1"}]
            manifest.write_text(json.dumps({"schema_version": 1, "checks": [{
                "source": "Test", "report": {"path": "input/mr.pdf", "page": 1},
                "books": [{"path": f"input/{path.name}", "annex": annex, "sheet": "Sheet", "candidates": candidates}
                          for path, annex in zip(books, ["Annex B02", "Annex A.1"])]
            }]}), encoding="utf-8")
            before = {p.name: p.read_bytes() for p in inputs.iterdir()}
            opts = SimpleNamespace(paths=list(map(str, books)), out=str(root / "out"), manifest=None,
                                   reported_reduction_checks=str(manifest), max_features=10, max_rows=10,
                                   max_sheets=10, check_overlaps=False, overlap_limit=10, hash_inputs=False)
            data = run(opts)
            result, = data["reported_reduction_checks"]
            claim, = result["claims"]
            self.assertEqual([(m["stored_match"], m["reconstructed_match"], m["year_labels_match"])
                              for m in claim["matches"]], [(True, True, False), (False, True, False)])
            self.assertEqual({i["code"] for i in data["issues"] if i["code"].startswith("REPORTED_REDUCTION_")},
                             {"REPORTED_REDUCTION_NOT_STORED_IN_CITED_ANNEX", "REPORTED_REDUCTION_PERIOD_MISMATCH"})
            self.assertEqual(before, {p.name: p.read_bytes() for p in inputs.iterdir()})

