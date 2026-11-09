import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.column_mapping_checks import row_status
from scripts.precheck import run


class ColumnMappingTests(unittest.TestCase):
    def test_direct_crossed_ambiguous_and_unavailable(self):
        for values, expected in [
            ((8, 5), "inverted"), ((5, 8), "direct"), ((2, 3), "different"), ((None, 8), "unavailable")
        ]:
            self.assertEqual(row_status(values, (5, 8), 0.01), expected)
        self.assertEqual(row_status((5.001, 5), (5, 5), 0.01), "ambiguous")

    def test_configured_columns_and_year_alignment(self):
        from openpyxl import Workbook

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            inputs = root / "input"
            inputs.mkdir()
            book = inputs / "tool.xlsx"
            wb = Workbook()
            ws = wb.active
            ws.title = "Table"
            ws.append(["Year", "Baseline", "Project"])
            ws.append(["January 2023", 8, 5])
            ws.append([2024, 9, 6])
            ms = wb.create_sheet("Model")
            ms.append([2023, 2024, 2025])
            ms.append([5, 6, 7])
            ms.append([8, 9, 10])
            wb.save(book)
            wb.close()
            original = book.read_bytes()
            manifest = root / "mapping.json"
            rule = {"workbook": "input/tool.xlsx", "unit": "tCO2e", "source": "fixture",
                    "absolute_tolerance": 0.01,
                    "table": {"sheet": "Table", "header_row": 1, "first_row": 2, "last_row": 3,
                              "year_column": "A", "baseline_column": "B", "project_column": "C",
                              "baseline_header": "Baseline", "project_header": "Project"},
                    "model": {"sheet": "Model", "first_column": "A", "year_row": 1,
                              "baseline_row": 2, "project_row": 3}}
            for case, expected in [("inverted", "SCENARIO_COLUMNS_INVERTED"),
                                   ("misaligned", "COLUMN_MAPPING_NOT_RUN"),
                                   ("wrong_header", "COLUMN_MAPPING_NOT_RUN")]:
                with self.subTest(case=case):
                    configured = {**rule, "model": dict(rule["model"]), "table": dict(rule["table"])}
                    if case == "misaligned":
                        configured["model"]["first_column"] = "B"
                    if case == "wrong_header":
                        configured["table"]["baseline_header"] = "Other"
                    manifest.write_text(json.dumps({"schema_version": 1, "checks": [configured]}), encoding="utf-8")
                    opts = SimpleNamespace(paths=[str(book)], out=str(root / case), manifest=None,
                                           column_mapping_checks=str(manifest), max_features=10, max_rows=10,
                                           max_sheets=10, check_overlaps=False, overlap_limit=10, hash_inputs=False)
                    report = run(opts)
                    self.assertIn(expected, {i["code"] for i in report["issues"]})
                    check, = report["files"][0]["details"]["column_mapping_checks"]
                    if case == "inverted":
                        self.assertEqual(check["counts"], {"inverted": 2})
                        self.assertEqual(check["comparisons"][0]["model"]["project"], {"cell": "A3", "value": 8})
                    else:
                        self.assertEqual(check["status"], "blocked")
            self.assertEqual(original, book.read_bytes())

