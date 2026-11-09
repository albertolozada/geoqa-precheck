"""Pruebas de regresión sobre datos sintéticos: sin tocar archivos de producción."""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.precheck import run


def checksum(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class GeoQATests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="geoqa_test_")
        self.root = Path(self.temp.name)
        self.data = self.root / "data"
        self.data.mkdir()
        self.out = self.root / "results"
        self.opts = SimpleNamespace(
            paths=[str(self.data)], out=str(self.out), manifest=None,
            max_features=20000, max_rows=3000, max_sheets=12,
            check_overlaps=False, overlap_limit=2000,
            hash_inputs=False, overwrite=False
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_csv_flags_and_no_source_modification(self):
        f = self.data / "records.csv"
        f.write_text("id,value\nA,10\nA,10\nB,\n", encoding="utf-8")
        before = checksum(f)
        report = run(self.opts)
        self.assertEqual(before, checksum(f))
        codes = {i["code"] for i in report["issues"]}
        self.assertIn("DUPLICATE_ROWS", codes)
        self.assertIn("DUPLICATE_ID", codes)
        self.assertTrue((self.out / "report.json").exists())
        self.assertTrue((self.out / "report.md").exists())
        self.assertTrue((self.out / "issues.csv").exists())

    def test_csv_sampling_is_explicit(self):
        f = self.data / "sample.csv"
        f.write_text("id,value\n1,1\n2,2\n3,3\n4,4\n", encoding="utf-8")
        self.opts.max_rows = 2
        report = run(self.opts)
        self.assertIn("SAMPLED_TABLE", {i["code"] for i in report["issues"]})
        self.assertTrue(report["files"][0]["details"]["sampled"])
        self.assertEqual(report["files"][0]["details"]["rows_checked"], 2)

    def test_existing_output_is_rejected(self):
        (self.data / "records.csv").write_text("id,value\n1,ok\n", encoding="utf-8")
        run(self.opts)
        with self.assertRaises(FileExistsError):
            run(self.opts)

    def test_vector_area_manifest(self):
        import geopandas as gpd
        from shapely.geometry import Polygon
        f = self.data / "square.gpkg"
        gdf = gpd.GeoDataFrame(
            {"id": ["A"]},
            geometry=[Polygon([(0, 0), (100, 0), (100, 100), (0, 100)])],
            crs="EPSG:6933"
        )
        gdf.to_file(f, driver="GPKG", layer="plot")
        manifest = self.root / "area.json"
        manifest.write_text(json.dumps({"area_checks": [{
            "path": str(f), "layer": "plot", "expected_ha": 1,
            "absolute_tolerance_ha": 0.01,
            "source": "Referencia de prueba - 1 ha"
        }]}), encoding="utf-8")
        self.opts.manifest = str(manifest)
        before = checksum(f)
        report = run(self.opts)
        self.assertEqual(before, checksum(f))
        self.assertEqual(report["summary"]["files_not_inspected"], 0)
        codes = {i["code"] for i in report["issues"]}
        self.assertIn("AREA_WITHIN_DECLARED_TOLERANCE", codes)
        self.assertAlmostEqual(report["files"][0]["details"]["layers"][0]["valid_polygon_area_ha"], 1, places=6)

    def test_vector_truncation_blocks_area_comparison(self):
        import geopandas as gpd
        from shapely.geometry import Polygon
        f = self.data / "plots.gpkg"
        gdf = gpd.GeoDataFrame(
            {"id": ["1", "2"]},
            geometry=[
                Polygon([(0, 0), (100, 0), (100, 100), (0, 100)]),
                Polygon([(100, 0), (200, 0), (200, 100), (100, 100)])
            ],
            crs="EPSG:6933"
        )
        gdf.to_file(f, driver="GPKG", layer="plots")
        manifest = self.root / "reference.json"
        manifest.write_text(json.dumps({"area_checks": [{
            "path": str(f), "layer": "plots", "expected_ha": 2,
            "absolute_tolerance_ha": 0.01, "source": "Prueba"
        }]}), encoding="utf-8")
        self.opts.manifest = str(manifest)
        self.opts.max_features = 1
        report = run(self.opts)
        codes = {i["code"] for i in report["issues"]}
        self.assertIn("VECTOR_PARTIAL_READ", codes)
        self.assertIn("AREA_COMPARISON_BLOCKED", codes)
        self.assertNotIn("AREA_WITHIN_DECLARED_TOLERANCE", codes)

    def test_missing_vector_crs(self):
        import geopandas as gpd
        from shapely.geometry import Polygon
        f = self.data / "without_crs.geojson"
        gdf = gpd.GeoDataFrame(
            {"id": ["A"]},
            geometry=[Polygon([(0, 0), (1, 0), (1, 1), (0, 1)])]
        )
        # GeoJSON assumes WGS84; use Shapefile without its .prj for a genuine missing-CRS test.
        f = self.data / "without_crs.shp"
        gdf.to_file(f, driver="ESRI Shapefile")
        report = run(self.opts)
        self.assertIn("MISSING_CRS", {i["code"] for i in report["issues"]})

    def test_raster_metadata_and_read_only(self):
        import numpy as np
        import rasterio
        from rasterio.transform import from_origin
        f = self.data / "surface.tif"
        with rasterio.open(f, "w", driver="GTiff", height=4, width=4, count=1,
                           dtype="uint8", crs="EPSG:6933",
                           transform=from_origin(0, 4, 1, 1)) as ds:
            ds.write(np.ones((1, 4, 4), dtype="uint8"))
        before = checksum(f)
        report = run(self.opts)
        self.assertEqual(before, checksum(f))
        self.assertEqual(report["files"][0]["details"]["width"], 4)
        self.assertIn("UNSPECIFIED_NODATA", {i["code"] for i in report["issues"]})

    def test_excel_sheet_limit_and_cached_values_warning(self):
        from openpyxl import Workbook
        f = self.data / "workbook.xlsx"
        wb = Workbook()
        ws = wb.active
        ws.title = "Datos"
        ws.append(["id", "area_ha"])
        ws.append(["A", 1.5])
        wb.create_sheet("Otros")
        wb.save(f)
        before = checksum(f)
        self.opts.max_sheets = 1
        report = run(self.opts)
        self.assertEqual(before, checksum(f))
        self.assertIn("SHEETS_NOT_INSPECTED", {i["code"] for i in report["issues"]})
        self.assertEqual(report["files"][0]["details"]["sheets_checked"], 1)

    def test_complex_worksheet_avoids_spurious_table_warnings(self):
        from openpyxl import Workbook
        f = self.data / "methodological_template.xlsx"
        wb = Workbook()
        ws = wb.active
        ws.title = "Emissions"
        ws.append([None, "Section title", None, None])
        ws.append([None, None, None, None])
        ws.append([None, "Year", "Emissions", "Description"])
        ws.append([None, 2024, 100, "Narrative"])
        wb.save(f)
        report = run(self.opts)
        codes = {i["code"] for i in report["issues"]}
        self.assertIn("COMPLEX_WORKSHEET_LAYOUT", codes)
        self.assertNotIn("BLANK_COLUMN_NAME", codes)
        self.assertNotIn("DUPLICATE_ROWS", codes)
        self.assertEqual(report["files"][0]["details"]["sheets"][0]["mode"], "complex_worksheet")

    def test_duplicate_polygons_block_reference_area(self):
        import geopandas as gpd
        from shapely.geometry import Polygon
        f = self.data / "duplicates.gpkg"
        geom = Polygon([(0, 0), (100, 0), (100, 100), (0, 100)])
        gpd.GeoDataFrame({"id": [1, 2]}, geometry=[geom, geom],
                         crs="EPSG:6933").to_file(f, driver="GPKG", layer="polygons")
        manifest = self.root / "check.json"
        manifest.write_text(json.dumps({"area_checks": [{
            "path": str(f), "layer": "polygons", "expected_ha": 2,
            "absolute_tolerance_ha": 0.01, "source": "Test reference"
        }]}), encoding="utf-8")
        self.opts.manifest = str(manifest)
        report = run(self.opts)
        codes = {i["code"] for i in report["issues"]}
        self.assertIn("DUPLICATE_GEOMETRY", codes)
        self.assertIn("AREA_COMPARISON_BLOCKED", codes)
        self.assertNotIn("AREA_WITHIN_DECLARED_TOLERANCE", codes)

    def test_polygon_overlaps_are_optional(self):
        import geopandas as gpd
        from shapely.geometry import Polygon
        f = self.data / "overlap.gpkg"
        gdf = gpd.GeoDataFrame(
            {"id": ["a", "b"]},
            geometry=[
                Polygon([(0, 0), (100, 0), (100, 100), (0, 100)]),
                Polygon([(50, 50), (150, 50), (150, 150), (50, 150)])
            ],
            crs="EPSG:6933"
        )
        gdf.to_file(f, driver="GPKG", layer="overlap")
        manifest = self.root / "overlap.json"
        manifest.write_text(json.dumps({"area_checks": [{
            "path": str(f), "layer": "overlap", "expected_ha": 2,
            "absolute_tolerance_ha": 0.01, "source": "Prueba"
        }]}), encoding="utf-8")
        self.opts.manifest = str(manifest)
        self.opts.check_overlaps = True
        for limit, expected_code in [(2000, "OVERLAPPING_POLYGONS"), (1, "OVERLAP_NOT_RUN")]:
            with self.subTest(limit=limit):
                self.opts.overlap_limit = limit
                self.opts.out = str(self.root / f"overlap_{limit}")
                report = run(self.opts)
                codes = {i["code"] for i in report["issues"]}
                self.assertIn(expected_code, codes)
                self.assertIn("AREA_COMPARISON_BLOCKED", codes)
                self.assertNotIn("AREA_WITHIN_DECLARED_TOLERANCE", codes)

    def test_geodesic_area_with_hole_and_mixed_ring_orientation(self):
        from pyproj import CRS
        from shapely.geometry import MultiPolygon, Polygon, box
        from shapely.geometry.polygon import orient
        from scripts.precheck import area_ha

        shell = box(0, 0, 2, 2)
        hole = box(0.5, 0.5, 1.5, 1.5)
        other = box(3, 0, 4, 1)
        geom = MultiPolygon([Polygon(shell.exterior.coords, [hole.exterior.coords]),
                             orient(other, sign=-1)])
        crs = CRS.from_epsg(4326)
        expected = area_ha(shell, crs)[0] - area_ha(hole, crs)[0] + area_ha(other, crs)[0]
        self.assertAlmostEqual(area_ha(geom, crs)[0], expected)

    def test_manifest_rejects_nonfinite_area(self):
        from scripts.precheck import load_area_rules

        manifest = self.root / "nonfinite.json"
        manifest.write_text(json.dumps({"area_checks": [{
            "path": "area.shp", "expected_ha": float("nan")
        }]}), encoding="utf-8")
        with self.assertRaises(ValueError):
            load_area_rules(manifest)

    def test_invalid_geometry_is_flagged(self):
        import geopandas as gpd
        from shapely.geometry import Polygon
        f = self.data / "bowtie.gpkg"
        invalid = Polygon([(0, 0), (100, 100), (0, 100), (100, 0)])
        self.assertFalse(invalid.is_valid)
        gpd.GeoDataFrame({"id": ["bad"]}, geometry=[invalid],
                         crs="EPSG:6933").to_file(f, driver="GPKG", layer="invalid")
        report = run(self.opts)
        self.assertIn("GEOS_INVALID_GEOMETRY", {i["code"] for i in report["issues"]})

    def test_arcgis_evidence_separates_geos_and_arcgis_findings(self):
        import geopandas as gpd
        from shapely.geometry import Polygon, box
        from shapely.affinity import translate
        from scripts.precheck import shapefile_hashes

        bowtie = Polygon([(0, 0), (10, 10), (0, 10), (10, 0)])
        shp = self.data / "features.shp"
        gpd.GeoDataFrame(geometry=[bowtie, translate(bowtie, xoff=20), box(40, 0, 50, 10)],
                         crs="EPSG:6933").to_file(shp)
        hashes = shapefile_hashes(shp)
        manifest = self.root / "arcgis.json"
        self.opts.arcgis_evidence = str(manifest)
        arc = [{"fid": 0, "problem": "self intersections"},
               {"fid": 2, "problem": "duplicate vertex"}]
        for case, problems, stale, limit in [
            ("verified", arc, False, 100),
            ("empty", [], False, 100),
            ("stale", arc, True, 100),
            ("partial", arc, False, 1),
            ("unknown_fid", [{"fid": 100, "problem": "self intersections"}], False, 100),
        ]:
            with self.subTest(case=case):
                self.opts.out = str(self.root / case)
                self.opts.max_features = limit
                evidence_hashes = {**hashes, ".shp": "0" * 64} if stale else hashes
                manifest.write_text(json.dumps({"schema_version": 1, "checks": [{
                    "path": str(shp), "source": "Check Geometry de prueba", "method": "ESRI",
                    "sha256": evidence_hashes, "problems": problems
                }]}), encoding="utf-8")
                report = run(self.opts)
                info = report["files"][0]["details"]["layers"][0]["arcgis_geometry_check"]
                codes = {item["code"] for item in report["issues"]}
                self.assertIn("GEOS_INVALID_GEOMETRY", codes)
                if case == "verified":
                    self.assertIn("ARCGIS_CONFIRMED_GEOMETRY_DEFECT", codes)
                    self.assertEqual((info["geos_only"], info["shared"], info["arcgis_only"]),
                                     (1, 1, 1))
                    self.assertEqual(info["problems"], arc)
                elif case == "empty":
                    self.assertEqual(info["status"], "matched")
                    self.assertEqual(info["geos_only"], 2)
                    self.assertNotIn("ARCGIS_CONFIRMED_GEOMETRY_DEFECT", codes)
                else:
                    self.assertEqual(info["status"], "not_applied")
                    self.assertIn("ARCGIS_EVIDENCE_NOT_APPLIED", codes)
                    self.assertNotIn("ARCGIS_CONFIRMED_GEOMETRY_DEFECT", codes)
        self.assertEqual(hashes, shapefile_hashes(shp))

    def test_output_inside_source_is_rejected(self):
        (self.data / "table.csv").write_text("id,value\n1,x\n", encoding="utf-8")
        self.opts.out = str(self.data / "results")
        with self.assertRaises(ValueError):
            run(self.opts)
        self.assertFalse((self.data / "results").exists())

    def test_overwrite_foreign_report_is_rejected(self):
        (self.data / "table.csv").write_text("id,value\n1,x\n", encoding="utf-8")
        self.out.mkdir()
        p = self.out / "report.json"
        p.write_text('{"tool":"another-program"}', encoding="utf-8")
        before = checksum(p)
        with self.assertRaises(FileExistsError):
            run(self.opts)
        self.assertEqual(before, checksum(p))

if __name__ == "__main__":
    unittest.main()
