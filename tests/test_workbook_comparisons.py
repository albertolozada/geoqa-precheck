import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.precheck import run


class WorkbookComparisonTests(unittest.TestCase):
    def test_compares_same_name_workbooks_by_cell_and_preserves_sources(self):
        from openpyxl import Workbook

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            books = []
            for tag, row, cached in [
                ("pd", [2, "=A1*2", "=A1+1", "=A1", None, True], b"4"),
                ("mr", [3, "=A1*2", "=A1+2", 3, "=A1", 1], b"6"),
            ]:
                parent = root / tag
                parent.mkdir()
                source = parent / "draft.xlsx"
                path = parent / "ToolC_v6.0.xlsx"
                wb = Workbook()
                wb.active.append(row)
                wb.create_sheet("Old" if tag == "pd" else "New")
                wb.save(source)
                wb.close()
                with ZipFile(source) as z, ZipFile(path, "w") as output:
                    for name in z.namelist():
                        data = z.read(name)
                        if name == "xl/worksheets/sheet1.xml":
                            # openpyxl writes the empty cached value as <v></v> or <v />, depending on version
                            old = next((o for o in (b"<f>A1*2</f><v></v>", b"<f>A1*2</f><v />") if o in data), None)
                            self.assertIsNotNone(old)
                            data = data.replace(old, b"<f>A1*2</f><v>" + cached + b"</v>")
                        output.writestr(name, data)
                books.append(path)
            before = [p.read_bytes() for p in books]
            manifest = root / "compare.json"
            manifest.write_text(json.dumps({"schema_version": 1, "checks": [{
                "before": "pd/ToolC_v6.0.xlsx", "after": "mr/ToolC_v6.0.xlsx",
                "label": "PD a MR", "source": "prueba", "declared_version": "v6.0"
            }]}), encoding="utf-8")
            opts = SimpleNamespace(paths=list(map(str, books)), out=str(root / "out"), manifest=None,
                                   workbook_comparisons=str(manifest), max_features=1, max_rows=1,
                                   max_sheets=1, check_overlaps=False, overlap_limit=1, hash_inputs=False)
            report = run(opts)
            comparison, = report["workbook_comparisons"]
            self.assertTrue(comparison["same_filename"])
            self.assertTrue(comparison["different_sha256"])
            self.assertEqual((comparison["changed_cells"], comparison["content_changes"],
                              comparison["cache_only_changes"]), (6, 5, 1))
            changes = comparison["sheets"][0]["changes"]
            self.assertEqual({c["cell"]: c["kind"] for c in changes}, {
                "A1": "value_changed", "B1": "cached_result_changed", "C1": "formula_changed",
                "D1": "formula_to_value", "E1": "formula_added", "F1": "value_changed"
            })
            self.assertEqual((changes[1]["cached_before"]["value"], changes[1]["cached_after"]["value"]), (4, 6))
            self.assertEqual([s["presence"] for s in comparison["sheets"]], ["both", "removed", "added"])
            self.assertEqual(before, [p.read_bytes() for p in books])

            opts.paths.pop()
            opts.out = str(root / "missing")
            report = run(opts)
            self.assertEqual(report["workbook_comparisons"][0]["status"], "blocked")
            self.assertIn("WORKBOOK_COMPARISON_NOT_RUN", {i["code"] for i in report["issues"]})

