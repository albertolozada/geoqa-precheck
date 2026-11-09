import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.precheck import run
from scripts.soc_checks import check_rule


class SoilCarbonChecksTests(unittest.TestCase):
    def test_initial_cohort_and_document_equation(self):
        inputs = {"initial": {"value": 120}, "carried": {"value": 120},
                  "partial": {"value": 5, "formula": "=A1*5/12"},
                  "monitored": {"value": 30, "formula": "=72*5/12"}, "total": {"value": 150}}
        rule = {"check": "initial_cohort", "baseline_area": "initial", "carried_area": "carried",
                "baseline_proration": "partial", "monitored_area": "monitored", "absolute_tolerance": 0.01}
        detail, code, _ = check_rule(rule, inputs.__getitem__)
        self.assertEqual(detail["baseline_area_if_prorated_ha"], 50)
        self.assertEqual(code, "SOC_BASELINE_COHORT_CARRIED_UNPRORATED")
        inputs["carried"]["value"] = 50
        self.assertIsNone(check_rule(rule, inputs.__getitem__)[1])
        inputs["partial"]["formula"] = "=A1*B1/12"
        with self.assertRaises(ValueError):
            check_rule(rule, inputs.__getitem__)
        equation = {"check": "reported_equation", "modeled_total": "total",
                    "reported_tco2e": 140, "absolute_tolerance": 0.01}
        detail, code, _ = check_rule(equation, inputs.__getitem__)
        self.assertEqual(detail["modeled_minus_equation_tco2e"], 10)
        self.assertEqual(code, "SOC_REPORTED_EQUATION_TOTAL_MISMATCH")

    def test_reconstruction_uses_configured_cohorts_and_read_only_book(self):
        from openpyxl import Workbook

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            inputs = root / "input"
            inputs.mkdir()
            book = inputs / "soil.xlsx"
            wb = Workbook()
            ws = wb.active
            ws.append([10, 20, 2, 0, 60, "=A1*B1", 59])
            wb.save(book)
            wb.close()
            before = book.read_bytes()
            manifest = root / "soc.json"

            def ref(cell):
                return {"sheet": "Sheet", "cell": cell}

            rules = [{"workbook": "input/soil.xlsx", "check": "annual_cos", "label": cell,
                      "source": "test cohort", "areas": [ref("A1"), ref("B1")],
                      "factor": ref("C1"), "applied": ref(cell), "absolute_tolerance": 0.01}
                     for cell in ["D1", "E1", "F1", "G1"]]
            manifest.write_text(json.dumps({"schema_version": 1, "checks": rules}), encoding="utf-8")
            opts = SimpleNamespace(paths=[str(book)], out=str(root / "out"), manifest=None,
                                   soc_checks=str(manifest), max_features=10, max_rows=10,
                                   max_sheets=1, check_overlaps=False, overlap_limit=10, hash_inputs=False)
            report = run(opts)
            results = report["files"][0]["details"]["soc_checks"]
            self.assertEqual([r["status"] for r in results], ["flagged", "matches", "blocked", "flagged"])
            self.assertEqual(results[0]["expected_tco2e"], 60)
            self.assertEqual([i["code"] for i in report["issues"] if i["code"].startswith("SOC_")], [
                "SOC_APPLIED_ZERO_WITH_POSITIVE_RECONSTRUCTION", "SOC_CHECK_NOT_RUN", "SOC_RECONSTRUCTION_MISMATCH"
            ])
            self.assertEqual(before, book.read_bytes())

