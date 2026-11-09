import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.precheck import run


class ParameterChecksTests(unittest.TestCase):
    def test_separates_amount_unit_and_period(self):
        from openpyxl import Workbook

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "input"
            source.mkdir()
            book = source / "tool.xlsx"
            wb = Workbook()
            ws = wb.active
            ws.title = "Model"
            ws.append([458000, 45.80, 45.88, "=B1"])
            wb.save(book)
            wb.close()
            before = hashlib.sha256(book.read_bytes()).hexdigest()
            manifest = root / "parameters.json"
            annual = {"start": "2024-01-01", "end": "2024-12-31"}
            different = {"start": "2025-01-01", "end": "2025-12-31"}
            cases = [
                ("converted", "ha/year", annual, "A1", "m2/year", annual, "compared", False, []),
                ("comparable_delta", "ha/year", annual, "B1", "ha/year", annual, "compared", True,
                 ["PARAMETER_VALUE_MISMATCH"]),
                ("nominal_delta", "ha", None, "B1", "ha/year", annual, "nominal_only", True,
                 ["PARAMETER_UNIT_BASIS_MISMATCH", "PARAMETER_PERIOD_NOT_DOCUMENTED",
                  "PARAMETER_NOMINAL_VALUE_MISMATCH"]),
                ("nominal_equal", "ha", None, "C1", "ha/year", annual, "nominal_only", False,
                 ["PARAMETER_UNIT_BASIS_MISMATCH", "PARAMETER_PERIOD_NOT_DOCUMENTED"]),
                ("other_period", "ha/year", annual, "C1", "ha/year", different, "nominal_only", False,
                 ["PARAMETER_PERIOD_MISMATCH"]),
                ("no_cache", "ha/year", annual, "D1", "ha/year", annual, "blocked", None,
                 ["PARAMETER_VALUE_UNAVAILABLE"]),
            ]
            for name, ref_unit, ref_period, cell, unit, period, status, exceeds, codes in cases:
                with self.subTest(case=name):
                    manifest.write_text(json.dumps({"schema_version": 1, "checks": [{
                        "workbook": "input/tool.xlsx", "absolute_tolerance": 0.1 if name == "converted" else 0.01,
                        "documented": {"id": "A", "value": 45.88, "unit": ref_unit,
                                       "period": ref_period, "source": "MR test"},
                        "targets": [{"sheet": "Model", "cell": cell, "unit": unit,
                                     "period": period, "source": "ToolC test"}],
                    }]}), encoding="utf-8")
                    opts = SimpleNamespace(paths=[str(book)], out=str(root / name), manifest=None,
                                           parameter_checks=str(manifest), max_features=10, max_rows=10,
                                           max_sheets=1, check_overlaps=False, overlap_limit=10, hash_inputs=False)
                    report = run(opts)
                    check, = report["files"][0]["details"]["parameter_checks"]
                    row, = check["comparisons"]
                    self.assertEqual(row["status"], status)
                    self.assertEqual(row.get("exceeds_tolerance"), exceeds)
                    self.assertEqual([i["code"] for i in report["issues"] if i["code"].startswith("PARAMETER_")], codes)
            self.assertEqual(before, hashlib.sha256(book.read_bytes()).hexdigest())

