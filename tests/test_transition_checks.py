import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.precheck import run
from scripts.transition_checks import has_additive_reference


class TransitionChecksTests(unittest.TestCase):
    def test_supported_direct_references(self):
        for formula in ["=$A$1", "=SUM($A$1,B2)", "=B2 + A1"]:
            self.assertTrue(has_additive_reference(formula, "A1"), formula)
        for formula in ["=A10", "=B2-A1", "=A1*0", "=SUM(A1:A3)", "=A1+A1", "=Other!A1"]:
            self.assertFalse(has_additive_reference(formula, "A1"), formula)

    def test_transition_statuses_and_component_breakdown(self):
        import geopandas as gpd
        from openpyxl import Workbook
        from shapely.geometry import box

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "input"
            source.mkdir()
            shp = source / "classes.shp"
            gpd.GeoDataFrame({"land": ["Manglar", "Bosque"], "ha": [2.0, 12.0]},
                             geometry=[box(0, 0, 100, 200), box(100, 0, 400, 400)],
                             crs="EPSG:6933").to_file(shp)
            book = source / "tool.xlsx"
            wb = Workbook()
            ws = wb.active
            ws.append([2, 2, 0, 6, "=A1"])
            wb.save(book)
            wb.close()
            before = {p.name: p.read_bytes() for p in source.iterdir()}
            manifest = root / "rules.json"
            base = {"vector": "input/classes.shp", "workbook": "input/tool.xlsx", "class_field": "land",
                    "class_value": "Manglar", "area": {"method": "attribute", "field": "ha", "unit": "ha"},
                    "sheet": "Sheet", "excel_unit": "ha", "absolute_tolerance_ha": 0.01,
                    "source": "synthetic transition"}
            for status, forest, mangrove, codes in [
                ("traceable", {"cells": ["A1"], "transition_cell": "A1"}, {"cells": ["C1"]}, []),
                ("possible_multiple_allocation", {"cells": ["A1"], "transition_cell": "A1"},
                 {"cells": ["B1"], "transition_cell": "B1"}, ["TRANSITION_POSSIBLE_MULTIPLE_ALLOCATION"]),
                ("not_traceable", {"cells": ["D1"]}, {"cells": ["C1"]}, ["TRANSITION_ACCOUNTING_NOT_TRACEABLE"]),
                ("blocked", {"cells": ["D1"]}, {"cells": ["E1"]}, ["TRANSITION_ACCOUNTING_NOT_VERIFIED"]),
            ]:
                with self.subTest(status=status):
                    config = {**base, "transition_accounting": {"forest": forest, "mangrove": mangrove}}
                    manifest.write_text(json.dumps({"schema_version": 1, "checks": [config]}), encoding="utf-8")
                    opts = SimpleNamespace(paths=[str(shp), str(book)], out=str(root / status), manifest=None,
                                           class_area_checks=str(manifest), max_features=10, max_rows=10,
                                           max_sheets=1, check_overlaps=False, overlap_limit=10, hash_inputs=False)
                    report = run(opts)
                    vector = next(r for r in report["files"] if r["type"] == ".shp")
                    check, = vector["details"]["layers"][0]["class_area_comparisons"]
                    self.assertEqual((check["status"], check["gis_ha"]), (status, 2.0))
                    self.assertEqual([i["code"] for i in report["issues"] if i["code"].startswith("TRANSITION_")], codes)
                    if status == "not_traceable":
                        self.assertEqual(check["accounting_components"]["mangrove"]["status"], "zero_applied")
            self.assertEqual(before, {p.name: p.read_bytes() for p in source.iterdir()})

