import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.monitoring_period_checks import compare_first
from scripts.precheck import run


class MonitoringPeriodChecksTests(unittest.TestCase):
    def test_first_baseline_direct_and_prorated_patterns(self):
        cache = SimpleNamespace(sheetnames=["Baseline", "Model"])
        class Sheets:
            sheetnames = cache.sheetnames
            def __getitem__(self, key):
                return {"Baseline": {"A1": SimpleNamespace(value=120)},
                        "Model": {"D1": SimpleNamespace(value=120)}}[key]

        first = {"cell": "D1", "source_sheet": "Baseline", "source_cell": "A1", "expected_months": 7}
        for formula, state in [
            ("=+'Baseline'!$A$1", "full_year_direct_reference"),
            ("=Baseline!A1*7/12", "proration_matches"),
            ("=Baseline!A1*5/12", "proration_differs"),
            ("=Baseline!A2*7/12", "blocked"),
        ]:
            with self.subTest(formula=formula):
                class Sheet:
                    title = "Model"
                    def __getitem__(self, cell):
                        return SimpleNamespace(value=formula, data_type="f")

                result = compare_first(first, Sheet(), Sheets(), [], lambda *args: None, "test")
                self.assertEqual(result["status"], state)

    def test_distinguishes_year_labels_exact_dates_and_fixed_zero(self):
        from openpyxl import Workbook

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "input"
            source.mkdir()
            book = source / "monitoring.xlsx"
            wb = Workbook()
            ws = wb.active
            ws.append([2025, 2026, 0])
            ws.append([date(2024, 1, 1), date(2025, 1, 1), "=0"])
            ws.append([date(2023, 1, 1), date(2024, 1, 1), 2])
            wb.save(book)
            wb.close()
            before = book.read_bytes()
            manifest = root / "monitoring.json"
            manifest.write_text(json.dumps({"schema_version": 1, "checks": [{
                "workbook": "input/monitoring.xlsx", "sheet": "Sheet", "source": "Prueba",
                "monitoring_period": {"start": "2023-05-31", "end": "2025-12-31"},
                "blocks": [{"label": str(row), "start_cell": f"A{row}", "end_cell": f"B{row}",
                            "result_cell": f"C{row}"} for row in (1, 2, 3)]
            }]}), encoding="utf-8")
            opts = SimpleNamespace(paths=[str(book)], out=str(root / "out"), manifest=None,
                                   monitoring_period_checks=str(manifest), max_features=10, max_rows=10,
                                   max_sheets=10, check_overlaps=False, overlap_limit=10, hash_inputs=False)
            report = run(opts)
            check, = report["files"][0]["details"]["monitoring_period_checks"]
            self.assertEqual([b["period_status"] for b in check["blocks"]], ["year_labels_only", "within", "outside"])
            self.assertEqual([b["result_kind"] for b in check["blocks"]], ["fixed_zero", "formula", "other"])
            self.assertTrue(check["blocks"][0]["label_outside_monitoring_years"])
            self.assertEqual(sum(i["code"] == "MONITORING_BLOCK_FIXED_ZERO" for i in report["issues"]), 1)
            self.assertEqual(before, book.read_bytes())

