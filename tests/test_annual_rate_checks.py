import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.precheck import run


class AnnualRateChecksTests(unittest.TestCase):
    def test_rates_and_inventory_scope(self):
        from openpyxl import Workbook

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "input"
            source.mkdir()
            book = source / "tool.xlsx"
            wb = Workbook()
            ws = wb.active
            ws.title = "Model"
            ws.append([120.8, 120.8, 150, "=A1"])
            wb.save(book)
            wb.close()
            (source / "layer.geojson").write_text(
                '{"type":"FeatureCollection","features":[]}', encoding="utf-8"
            )
            before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in source.iterdir()}
            manifest = root / "annual.json"
            rule = {"workbook": "input/tool.xlsx", "sheet": "Model", "domain": "project", "unit": "ha/year",
                    "source": "Fixture", "inventory_source": "Fixture scope",
                    "rates": [{"year": 2024, "cell": "A1"}, {"year": 2025, "cell": "B1"}]}
            snapshot = {"year": 2025, "kind": "coverage_snapshot", "path": "input/layer.geojson"}
            annual_2024 = {**snapshot, "kind": "annual_loss", "year": 2024}
            annual_2025 = {**snapshot, "kind": "annual_loss"}
            cases = [
                ("unsupported", [snapshot], "B1", [2024, 2025], "checked"),
                ("one_year_supported", [snapshot, annual_2024], "B1", [2025], "checked"),
                ("supported", [annual_2024, annual_2025], "B1", [], "checked"),
                ("different", [snapshot], "C1", [], "checked"),
                ("uncached", [snapshot], "D1", [], "blocked"),
                ("missing_layer", [{**snapshot, "path": "missing.geojson"}], "B1", [], "blocked"),
            ]
            for case, inventory, cell, unsupported, status in cases:
                with self.subTest(case=case):
                    rates = [rule["rates"][0], {"year": 2025, "cell": cell}]
                    configured = {**rule, "rates": rates, "inventory": inventory}
                    manifest.write_text(json.dumps({"schema_version": 1, "checks": [configured]}),
                                        encoding="utf-8")
                    opts = SimpleNamespace(paths=[str(book)], out=str(root / case), manifest=None,
                                           annual_rate_checks=str(manifest), max_features=10, max_rows=10,
                                           max_sheets=1, check_overlaps=False, overlap_limit=10, hash_inputs=False)
                    report = run(opts)
                    detail, = report["files"][0]["details"]["annual_rate_checks"]
                    self.assertEqual(detail["status"], status)
                    alerts = [i for i in report["issues"]
                              if i["code"] == "REPEATED_ANNUAL_RATE_WITHOUT_CARTOGRAPHIC_SUPPORT"]
                    self.assertEqual(len(alerts), int(bool(unsupported)))
                    if unsupported:
                        self.assertEqual(detail["repeated_rates"][0]["years_without_annual_loss_listed"], unsupported)
                    if case == "unsupported":
                        self.assertEqual([r["inventory_status"] for r in detail["rates"]],
                                         ["not_listed", "coverage_only"])
                    if case == "different":
                        self.assertEqual(detail["repeated_rates"], [])
            after = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in source.iterdir()}
            self.assertEqual(before, after)

