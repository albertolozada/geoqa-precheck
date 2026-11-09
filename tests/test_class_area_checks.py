import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.precheck import run


class ClassAreaChecksTests(unittest.TestCase):
    def test_class_area_reconciliation_and_blocked_controls(self):
        import geopandas as gpd
        from openpyxl import Workbook
        from shapely.geometry import box

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "input"
            source.mkdir()
            shp = source / "classes.shp"
            gpd.GeoDataFrame({"land": ["forest", "forest", "other"], "area_m2": [100, 100, 900]},
                             geometry=[box(0, 0, 10, 10), box(10, 0, 20, 10), box(40, 0, 70, 30)],
                             crs="EPSG:6933").to_file(shp)
            workbook = source / "tool.xlsx"
            wb = Workbook()
            ws = wb.active
            ws.title = "Model"
            ws["A1"], ws["A2"], ws["A3"] = 150, 200, "=A1"
            wb.save(workbook)
            wb.close()
            before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in source.iterdir()}
            manifest = root / "rules.json"
            rule = {"vector": "input/classes.shp", "workbook": "input/tool.xlsx", "class_field": "land",
                    "class_value": "forest", "area": {"method": "attribute", "field": "area_m2", "unit": "m2"},
                    "sheet": "Model", "cell": "A1", "excel_unit": "m2", "absolute_tolerance_ha": 0.0001,
                    "source": "Prueba de clase con unidades explícitas"}
            for case, override, expected, limit in [
                ("attribute", {}, "exceeds_tolerance", 100),
                ("geometry", {"area": {"method": "geometry"}, "cell": "A2"}, "within_tolerance", 100),
                ("uncached", {"cell": "A3"}, "blocked", 100),
                ("missing_class", {"class_value": "missing"}, "blocked", 100),
                ("partial", {}, "blocked", 1),
                ("multi", {"class_values": ["forest", "other"], "cells": ["A1", "A2"]},
                 "exceeds_tolerance", 100),
                ("multi_missing_class", {"class_values": ["forest", "missing"]}, "blocked", 100),
                ("multi_uncached", {"cells": ["A1", "A3"]}, "blocked", 100),
            ]:
                with self.subTest(case=case):
                    configured = {**rule, **override}
                    if "class_values" in override:
                        configured.pop("class_value")
                    if "cells" in override:
                        configured.pop("cell")
                    manifest.write_text(json.dumps({"schema_version": 1, "checks": [configured]}),
                                        encoding="utf-8")
                    opts = SimpleNamespace(paths=[str(shp), str(workbook)], out=str(root / case), manifest=None,
                                           class_area_checks=str(manifest), max_features=limit,
                                           max_rows=10, max_sheets=1, check_overlaps=False,
                                           overlap_limit=10, hash_inputs=False)
                    report = run(opts)
                    vector = next(r for r in report["files"] if r["type"] == ".shp")
                    result, = vector["details"]["layers"][0]["class_area_comparisons"]
                    self.assertEqual(result["status"], expected)
                    if case in ("attribute", "geometry"):
                        self.assertAlmostEqual(result["gis_ha"], 0.02)
                        self.assertEqual(result["features"], 2)
                    if case == "attribute":
                        self.assertAlmostEqual(result["delta_ha"], 0.005)
                    if case == "multi":
                        self.assertEqual(result["gis_components"], [
                            {"class_value": "forest", "area_ha": 0.02, "features": 2, "geos_invalid_features": 0},
                            {"class_value": "other", "area_ha": 0.09, "features": 1, "geos_invalid_features": 0},
                        ])
                        self.assertEqual(result["excel_components"], [
                            {"cell": "A1", "area_ha": 0.015}, {"cell": "A2", "area_ha": 0.02},
                        ])
                        self.assertAlmostEqual(result["delta_ha"], 0.075)
            after = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in source.iterdir()}
            self.assertEqual(before, after)

