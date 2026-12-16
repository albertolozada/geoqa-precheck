"""Pruebas del agente de QA espacial con datos deliberadamente corruptos."""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

import geopandas as gpd
import shapely
from shapely.geometry import Point, Polygon, box

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import qa_agent  # noqa: E402
import spatial_checks as sc  # noqa: E402
import spatial_qa  # noqa: E402

# Área de prueba cerca de Madrid, en grados: lon -3.70 a -3.60, lat 40.40 a 40.50.
W, S, E, N = -3.70, 40.40, -3.60, 40.50
AREA = box(W, S, E, N)


def gdf(rows, geoms, crs=4326):
    return gpd.GeoDataFrame(rows, geometry=geoms, crs=crs)


def context(layers, **kw):
    lyrs = {name: sc.Layer(name, frame, role) for name, (frame, role) in layers.items()}
    metric, area = sc.local_crs([l.frame for l in lyrs.values()])
    return sc.Context(layers=lyrs, metric_crs=metric, area_crs=area, **kw)


def codes(findings, code=None):
    return [f for f in findings if f.code == code] if code else sorted({f.code for f in findings})


def area_layer():
    return gdf({"name": ["proyecto"]}, [AREA])


def strata_layer():
    west = box(W, S, -3.65, N)
    east = box(-3.66, S, E, N)  # se solapa con west en una franja de 0.01 grados
    return gdf({"stratum": ["A", "B"]}, [west, east])


class CheckRegistryTests(unittest.TestCase):
    def test_every_check_has_the_same_interface(self):
        ctx = context({"area": (area_layer(), "area")})
        self.assertGreaterEqual(len(sc.REGISTRY), 8)
        for name, fn in sc.REGISTRY.items():
            out = fn(ctx)
            self.assertIsInstance(out, list, name)
            for f in out:
                self.assertIsInstance(f, sc.Finding)
                self.assertIn(f.severity, {"blocked", "warning", "info"})

    def test_clean_layers_give_no_warnings(self):
        pts = gdf({"plot": [1, 2], "stratum": ["A", "B"]}, [Point(-3.69, 40.45), Point(-3.62, 40.45)])
        strata = gdf({"stratum": ["A", "B"]}, [box(W, S, -3.65, N), box(-3.65, S, E, N)])
        ctx = context({"area": (area_layer(), "area"), "strata": (strata, "strata"), "plots": (pts, "points")},
                      stratum_field="stratum", point_stratum_field="stratum")
        found = sc.run_checks(ctx)
        self.assertEqual([f for f in found if f.severity != "info"], [])


class GeometryTests(unittest.TestCase):
    def test_bowtie_goes_to_review_and_inverted_hole_is_repaired(self):
        bowtie = Polygon([(-3.69, 40.41), (-3.67, 40.43), (-3.67, 40.41), (-3.69, 40.43)])
        d = 0.001
        hole = Polygon([(W, S), (W + 10 * d, S), (W + 10 * d, S + 10 * d), (W + 5 * d, S + 10 * d),
                        (W + 7 * d, S + 5 * d), (W + 3 * d, S + 5 * d), (W + 5 * d, S + 10 * d), (W, S + 10 * d)])
        layer = gdf({"id": [1, 2]}, [bowtie, hole])
        ctx = context({"poly": (layer, "strata")})
        found = codes(sc.run_checks(ctx, ["invalid_geometry"]), "INVALID_GEOMETRY")
        self.assertEqual(sorted(f.fids[0] for f in found), [0, 1])
        decisions = {p.finding.fids[0]: p for p in qa_agent.interpret(found, ctx)}
        self.assertEqual(decisions[0].decision, qa_agent.REVIEW)
        self.assertEqual(decisions[1].decision, qa_agent.AUTO)
        self.assertTrue(decisions[1].new_geometry.is_valid)
        self.assertLess(decisions[1].extra["area_change_pct"], 0.1)
        # make_valid solo informa: la capa original sigue igual
        self.assertFalse(layer.geometry.iloc[1].is_valid)

    def test_null_and_empty_geometries(self):
        layer = gdf({"id": [1, 2, 3]}, [AREA, None, Polygon()])
        ctx = context({"poly": (layer, "strata")})
        found = codes(sc.run_checks(ctx, ["empty_geometry"]), "EMPTY_GEOMETRY")
        fids = sorted(fid for f in found for fid in f.fids)
        self.assertEqual(fids, [1, 2])
        self.assertTrue(all(p.decision == qa_agent.REVIEW for p in qa_agent.interpret(found, ctx)))

    def test_duplicates_same_and_different_attributes(self):
        a, b = box(-3.69, 40.41, -3.68, 40.42), box(-3.66, 40.41, -3.65, 40.42)
        layer = gdf({"name": ["x", "x", "y", "z"]}, [a, shapely.normalize(a), b, b])
        ctx = context({"poly": (layer, "other")})
        found = codes(sc.run_checks(ctx, ["duplicate_geometry"]), "DUPLICATE_GEOMETRY")
        props = {tuple(p.finding.fids): p for p in qa_agent.interpret(found, ctx)}
        self.assertEqual(props[(0, 1)].decision, qa_agent.AUTO)
        self.assertEqual(props[(2, 3)].decision, qa_agent.REVIEW)

    def test_overlap_is_measured_in_hectares(self):
        ctx = context({"strata": (strata_layer(), "strata")})
        found = codes(sc.run_checks(ctx, ["overlap"]), "OVERLAPPING_POLYGONS")
        self.assertEqual(len(found), 1)
        # franja de 0.01 grados de longitud (unos 848 m a 40.45 N) por 0.1 de latitud (unos 11.1 km)
        self.assertAlmostEqual(found[0].values["overlap_ha"], 942.0, delta=5.0)

    def test_overlap_check_is_vectorized(self):
        cells = [box(W + i * 0.001, S + j * 0.001, W + (i + 1) * 0.001, S + (j + 1) * 0.001)
                 for i in range(60) for j in range(60)]
        cells.append(box(W + 0.0105, S + 0.0105, W + 0.0115, S + 0.0115))  # una celda desplazada
        ctx = context({"grid": (gdf({"i": range(len(cells))}, cells), "strata")})
        found = codes(sc.run_checks(ctx, ["overlap"]), "OVERLAPPING_POLYGONS")
        self.assertEqual(len(found), 4)


class PointTests(unittest.TestCase):
    def setUp(self):
        self.points = gdf(
            {"plot": [1, 2, 3, 4, 5, 6], "stratum": ["A", "B", "A", "B", "B", "A"]},
            [Point(E, 40.45),          # 0 sobre el límite este
             Point(40.45, -3.62),      # 1 lon/lat intercambiadas
             Point(-3.55, 40.45),      # 2 fuera, a unos 4 km
             Point(-3.69, 40.45),      # 3 declara B pero cae en A
             Point(-3.6002, 40.47),    # 4 a unos 17 m del borde
             Point(-3.655, 40.45)],    # 5 dentro del solape A/B: no se juzga el estrato
        )
        self.ctx = context({"area": (area_layer(), "area"), "strata": (strata_layer(), "strata"),
                            "plots": (self.points, "points")},
                           stratum_field="stratum", point_stratum_field="stratum")
        self.found = sc.run_checks(self.ctx)

    def by_code(self, code):
        return [f.fids[0] for f in codes(self.found, code)]

    def test_edge_cases_are_classified(self):
        self.assertEqual(self.by_code("POINT_ON_BOUNDARY"), [0])
        self.assertEqual(self.by_code("SWAPPED_COORDINATES"), [1])
        self.assertEqual(self.by_code("POINT_OUTSIDE_AREA"), [2])
        self.assertEqual(self.by_code("WRONG_STRATUM"), [3])
        self.assertEqual(self.by_code("POINT_NEAR_EDGE"), [4])
        self.assertNotIn(1, self.by_code("POINT_OUTSIDE_AREA"))

    def test_only_the_swap_is_automatic(self):
        props = qa_agent.interpret(self.found, self.ctx)
        auto = [p for p in props if p.decision == qa_agent.AUTO]
        self.assertEqual([p.finding.code for p in auto], ["SWAPPED_COORDINATES"])
        fixed = auto[0].new_geometry
        self.assertAlmostEqual(fixed.x, -3.62)
        self.assertAlmostEqual(fixed.y, 40.45)

    def test_missing_crs_blocks_and_hints_degrees(self):
        frame = self.points.copy().set_crs(None, allow_override=True)
        ctx = context({"plots": (frame, "points")})
        found = codes(sc.run_checks(ctx, ["crs"]), "MISSING_CRS")
        self.assertEqual(found[0].severity, "blocked")
        prop = qa_agent.decide(found[0], ctx)
        self.assertEqual(prop.decision, qa_agent.REVIEW)
        self.assertIn("EPSG:4326", prop.rationale)


class CliTests(unittest.TestCase):
    def test_end_to_end_never_touches_inputs(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            src = root / "entrega"
            src.mkdir()
            area_layer().to_file(src / "area.gpkg", driver="GPKG")
            strata_layer().to_file(src / "estratos.gpkg", driver="GPKG")
            pts = gdf({"plot": [1, 1, 3, 4], "stratum": ["A", "A", "A", "A"]},
                      [Point(-3.69, 40.45), Point(-3.69, 40.45), Point(40.45, -3.69), Point(-3.55, 40.45)])
            pts.to_file(src / "parcelas.gpkg", driver="GPKG")
            other = gdf({"name": ["reserva"]}, [box(-3.62, 40.48, -3.58, 40.52)])
            other.to_file(src / "reserva.gpkg", driver="GPKG")
            digest = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in src.iterdir()}

            argv = ["--area", str(src / "area.gpkg"), "--strata", str(src / "estratos.gpkg"),
                    "--stratum-field", "stratum", "--points", str(src / "parcelas.gpkg"),
                    "--other", str(src / "reserva.gpkg"), "--aplicar", "--pdf", "--out", str(root / "qa")]
            self.assertEqual(spatial_qa.main(argv), 0)
            out = root / "qa"
            for name in ("hallazgos.csv", "hallazgos.gpkg", "registro_cambios.csv", "revision_humana.csv",
                         "resumen.json", "mapa_hallazgos.png", "informe_qa.pdf"):
                self.assertTrue((out / name).exists(), name)
            summary = json.loads((out / "resumen.json").read_text(encoding="utf-8"))
            found = {r["code"] for r in summary["findings"]}
            self.assertTrue({"SWAPPED_COORDINATES", "POINT_OUTSIDE_AREA", "OVERLAPPING_POLYGONS",
                             "OVERLAP_WITH_OTHER_LAYER", "DUPLICATE_GEOMETRY"} <= found)

            fixed = gpd.read_file(out / "corregidas" / "parcelas_corregida.gpkg")
            self.assertEqual(len(fixed), 3)  # la copia exacta se retira
            self.assertTrue(any(abs(g.x + 3.69) < 1e-9 and abs(g.y - 40.45) < 1e-9 for g in fixed.geometry))
            self.assertFalse((out / "corregidas" / "estratos_corregida.gpkg").exists())  # solape: no se toca
            self.assertEqual(digest, {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in src.iterdir()})
            # una segunda ejecución sobre la misma carpeta se rechaza
            self.assertEqual(spatial_qa.main(argv), 2)

    def test_out_inside_inputs_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            src = Path(folder)
            area_layer().to_file(src / "area.gpkg", driver="GPKG")
            self.assertEqual(spatial_qa.main(["--area", str(src / "area.gpkg"), "--out", str(src / "qa")]), 2)
            self.assertFalse((src / "qa").exists())


if __name__ == "__main__":
    unittest.main()
