import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.conservation_checks import extract_claims, summarize
from scripts.precheck import run


class ConservationChecksTests(unittest.TestCase):
    def test_extracts_one_paired_statement_and_rejects_ambiguity(self):
        text = "conservation of\n2,450.0 hectares of terrestrial forests and 720.0 hectares of mangroves"
        self.assertEqual(extract_claims(text), {"forest": 2450, "mangrove": 720})
        for invalid in ("conservation of 3 hectares of mangroves", f"{text}\n{text}"):
            with self.subTest(text=invalid), self.assertRaises(ValueError):
                extract_claims(invalid)

    def test_reconciles_domains_without_mutating_sources(self):
        import geopandas as gpd
        from shapely.geometry import box
        try:
            import fitz
        except ImportError:
            self.skipTest("PyMuPDF is optional")

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "input"
            source.mkdir()
            report = source / "mr.pdf"
            with fitz.open() as pdf:
                page = pdf.new_page()
                page.insert_text((30, 50), "conservation of 5 hectares of terrestrial forests and 3 hectares of mangroves")
                pdf.save(report)
            domains = {}
            for key, retained, transitions, areas in [
                ("forest", "Bosque", ["No bosque", "Manglar"], [30000, 15000, 5000]),
                ("mangrove", "Manglar", ["No bosque", "Bosque"], [30000]),
            ]:
                layer = source / f"{key}.shp"
                frame = gpd.GeoDataFrame({"cover": [retained, *transitions][:len(areas)], "area": areas},
                                         geometry=[box(20*i, 0, 20*i+10, 10) for i in range(len(areas))],
                                         crs="EPSG:6933")
                frame.to_file(layer)
                domains[key] = {"vector": f"input/{key}.shp", "class_field": "cover", "area_field": "area",
                                "area_unit": "m2", "retained_class": retained, "loss_classes": transitions}
                if key == "forest":
                    with self.assertRaises(ValueError):
                        summarize(frame.assign(cover="unknown"), domains[key])
            before = {p.name: p.read_bytes() for p in source.iterdir()}
            manifest = root / "conservation.json"
            manifest.write_text(json.dumps({"schema_version": 1, "checks": [{
                "source": "Fixture", "report": {"path": "input/mr.pdf", "page": 1},
                "absolute_tolerance_ha": 0.01, "domains": domains
            }]}), encoding="utf-8")
            opts = SimpleNamespace(paths=[str(source / f"{k}.shp") for k in domains], out=str(root / "out"),
                                   manifest=None, conservation_checks=str(manifest), max_features=10,
                                   max_rows=10, max_sheets=10, check_overlaps=False, overlap_limit=10,
                                   hash_inputs=False)
            result = run(opts)
            check, = result["conservation_checks"]
            self.assertEqual(check["domains"]["forest"]["reported_minus_retained_ha"], 2)
            self.assertEqual(check["domains"]["forest"]["loss_ha"], 2)
            self.assertEqual(check["domains"]["mangrove"]["loss_ha"], 0)
            self.assertEqual(sum(i["code"] == "REPORTED_CONSERVATION_EXCEEDS_RETAINED_COVER"
                                 for i in result["issues"]), 1)
            opts.max_features = 1
            opts.out = str(root / "partial")
            partial, = run(opts)["conservation_checks"]
            self.assertEqual(partial["domains"]["forest"]["status"], "blocked")
            self.assertEqual(before, {p.name: p.read_bytes() for p in source.iterdir()})

