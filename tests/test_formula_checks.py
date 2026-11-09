import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.formula_checks import documented_months, embedded_literals, load_rules, monthly_factor, zero_floor_pattern
from scripts.formula_checks import zero_floor_impact, zero_floor_leakage_impact
from scripts.precheck import run


class FormulaChecksTests(unittest.TestCase):
    def test_isolates_additive_leakage_and_preserves_zero_floor(self):
        rule = {"baseline_leakage_cell": "B1", "project_leakage_cell": "C1", "absolute_tolerance": 0.01}
        sheet = {cell: SimpleNamespace(value=value) for cell, value in
                 {"A1": 10, "B1": 5, "C1": 0, "D1": 2, "E1": 30}.items()}
        formula = "=MAX(0,D1*(A1+($B$1-C1)))"
        impact = zero_floor_leakage_impact("E1", formula, sheet, rule)
        self.assertEqual((impact["additive_leakage_before_floor"], impact["with_minus_without_leakage"]),
                         (10, 10))
        self.assertEqual(impact["without_leakage_clipped"], 20)
        self.assertEqual(impact["cache_status"], "matches")
        sheet["A1"].value = -3
        sheet["E1"].value = 4
        impact = zero_floor_leakage_impact("E1", formula, sheet, rule)
        self.assertEqual((impact["additive_leakage_before_floor"], impact["with_minus_without_leakage"]),
                         (10, 4))
        self.assertEqual(impact["without_leakage_unclipped"], -6)
        sheet["A1"].value = -8
        self.assertEqual(zero_floor_leakage_impact("E1", formula, sheet, rule)["with_minus_without_leakage"], 0)
        for unsupported in ["=MAX(0,D1*(A1+(C1-B1)))", "=MAX(0,D1*(A1-(B1-C1)))",
                            "=MAX(0,D1*(B1+(B1-C1)))"]:
            self.assertEqual(zero_floor_leakage_impact("E1", unsupported, sheet, rule)["status"], "blocked")
        sheet["C1"].value = 1
        self.assertEqual(zero_floor_leakage_impact("E1", formula, sheet, rule)["status"], "condition_not_met")

    def test_leakage_impact_is_reported_through_formula_manifest(self):
        from openpyxl import Workbook

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "input"
            source.mkdir()
            book = source / "leakage.xlsx"
            wb = Workbook()
            wb.active.append([10, 5, 0, 2, "=MAX(0,D1*(A1+(B1-C1)))"])
            wb.save(book)
            wb.close()
            original = book.read_bytes()
            manifest = root / "leakage.json"
            manifest.write_text(json.dumps({"schema_version": 1, "checks": [{
                "path": "input/leakage.xlsx", "sheet": "Sheet", "range": "E1",
                "check": "zero_floor_leakage_impact", "source": "Prueba", "unit": "tCO2e",
                "absolute_tolerance": 0.01, "baseline_leakage_cell": "B1", "project_leakage_cell": "C1"
            }]}), encoding="utf-8")
            opts = SimpleNamespace(paths=[str(book)], out=str(root / "out"), manifest=None,
                                   formula_checks=str(manifest), max_features=10, max_rows=10,
                                   max_sheets=10, check_overlaps=False, overlap_limit=10, hash_inputs=False)
            report = run(opts)
            rule, = report["files"][0]["details"]["formula_checks"]
            impact, = rule["zero_floor_leakage_impacts"]
            self.assertEqual(impact["with_minus_without_leakage"], 10)
            self.assertIn("FORMULA_BASELINE_LEAKAGE_INCREASES_REDUCTIONS", {i["code"] for i in report["issues"]})
            self.assertEqual(book.read_bytes(), original)

    def test_reconstructs_floor_impact_from_local_cached_operands(self):
        sheet = {name: SimpleNamespace(value=value) for name, value in
                 {"A1": -5, "B1": 2, "C1": 0, "D1": 4, "E1": 10, "F1": None}.items()}
        result = zero_floor_impact("C1", "=IF(($A$1+B1)*2<0,0,($A$1+B1)*2)", sheet, 0.01)
        self.assertEqual((result["unclipped"], result["clipped"], result["clipped_minus_unclipped"]),
                         (-6, 0, 6))
        self.assertEqual(result["inputs"], {"A1": -5, "B1": 2})
        self.assertEqual(result["cache_status"], "matches")
        positive = zero_floor_impact("D1", "=MAX(0,10-12/2)", sheet, 0.01)
        self.assertEqual((positive["unclipped"], positive["clipped_minus_unclipped"]), (4, 0))
        self.assertEqual(positive["cache_status"], "matches")
        stale = zero_floor_impact("E1", "=MAX(0,A1)", sheet, 0.01)
        self.assertEqual(stale["cache_status"], "differs")
        for formula in ["=MAX(0,F1)", "=MAX(0,Other!A1)", "=MAX(0,A1/0)", "=MAX(0,SUM(A1:B1))"]:
            self.assertEqual(zero_floor_impact("C1", formula, sheet, 0.01)["status"], "blocked")
        self.assertEqual(zero_floor_impact("C1", None, sheet, 0.01),
                         {"cell": "C1", "cached_result": 0, "status": "no_supported_floor"})

    def test_impact_control_reports_cached_result_unavailable_without_recalculation(self):
        from openpyxl import Workbook

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "input"
            source.mkdir()
            book = source / "floor.xlsx"
            wb = Workbook()
            wb.active.append([-10, "=MAX(A1,0)", 0])
            wb.save(book)
            wb.close()
            before = book.read_bytes()
            manifest = root / "floor.json"
            manifest.write_text(json.dumps({"schema_version": 1, "checks": [{
                "path": "input/floor.xlsx", "sheet": "Sheet", "range": "B1:C1", "check": "zero_floor_impact",
                "source": "Prueba", "unit": "tCO2e", "absolute_tolerance": 0.01
            }]}), encoding="utf-8")
            opts = SimpleNamespace(paths=[str(book)], out=str(root / "out"), manifest=None,
                                   formula_checks=str(manifest), max_features=10, max_rows=10,
                                   max_sheets=10, check_overlaps=False, overlap_limit=10, hash_inputs=False)
            report = run(opts)
            detail, = report["files"][0]["details"]["formula_checks"]
            impact, fixed = detail["zero_floor_impacts"]
            self.assertEqual(impact["clipped_minus_unclipped"], 10)
            self.assertEqual(impact["cache_status"], "unavailable")
            self.assertEqual(fixed["status"], "no_supported_floor")
            self.assertEqual(before, book.read_bytes())

    def test_extracts_numeric_operands_without_confusing_text_or_references(self):
        for formula, expected in [
            ("=G26*(1-50%)", [("percent", "50%")]),
            ("=G31*(1+10%)", [("percent", "10%")]),
            ("=A1*(1-0.167)", [("decimal_fraction", "0.167")]),
            ("=+A1*0.416666666666667", [("decimal_fraction", "0.416666666666667")]),
            ("=LB_Def_Bos!G26*5/12", [("month_fraction", "5/12")]),
            ("=120.8*5/12", [("number", "120.8"), ("month_fraction", "5/12")]),
            ('=IF(A2024>0,"50% y 5/12",B5+1)', []),
            ("=SUM(A1:A5)+$B$12", []),
        ]:
            with self.subTest(formula=formula):
                actual = embedded_literals(formula)
                self.assertEqual([(v["kind"], v["literal"]) for v in actual["literals"]], expected)
        self.assertTrue(embedded_literals("=42*486.36")["numeric_only"])
        self.assertTrue(embedded_literals("=7*1.1")["numeric_only"])
        self.assertFalse(embedded_literals("=A1*5/12")["numeric_only"])

    def test_embedded_parameters_are_reported_in_the_configured_range(self):
        from openpyxl import Workbook

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "input"
            source.mkdir()
            book = source / "constants.xlsx"
            wb = Workbook()
            wb.active.append(["=B2*(1-50%)", "=A2*5/12", "=A2024+1", "=A1*10%"])
            wb.save(book)
            wb.close()
            before = book.read_bytes()
            manifest = root / "constants.json"
            manifest.write_text(json.dumps({"schema_version": 1, "checks": [{
                "path": "input/constants.xlsx", "sheet": "Sheet", "range": "A1:C1",
                "check": "embedded_parameters", "source": "Rango de prueba"
            }]}), encoding="utf-8")
            opts = SimpleNamespace(paths=[str(book)], out=str(root / "out"), manifest=None,
                                   formula_checks=str(manifest), max_features=10, max_rows=10,
                                   max_sheets=1, check_overlaps=False, overlap_limit=10, hash_inputs=False)
            report = run(opts)
            detail, = report["files"][0]["details"]["formula_checks"]
            self.assertEqual([c["cell"] for c in detail["embedded_parameter_cells"]], ["A1", "B1"])
            self.assertIn("FORMULA_EMBEDDED_NUMERIC_PARAMETERS", {i["code"] for i in report["issues"]})
            self.assertEqual(before, book.read_bytes())

    def test_documented_months_and_literal_proration_patterns(self):
        self.assertEqual(documented_months({"start": "2023-05-31", "end": "2023-12-31"}), 7)
        self.assertEqual(documented_months({"start": "2024-01-31", "end": "2024-02-29"}), 1)
        with self.assertRaises(ValueError):
            documented_months({"start": "2023-05-31", "end": "2023-12-30"})
        for formula in ["=+F2*5/12", "=120.8*5/12", "=A1*(5/12)", "=(5/12)*A1", "=5/12"]:
            with self.subTest(formula=formula):
                self.assertEqual(monthly_factor(formula), 5)
        for formula in ["=A1*B1/12", "=A1*5/365", "=A1+5/12", "=IF(A1,5/12,0)", "=A1*(5/12)*(2/12)"]:
            with self.subTest(formula=formula):
                self.assertIsNone(monthly_factor(formula))

    def test_proration_reports_match_mismatch_and_unverified(self):
        from openpyxl import Workbook

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "input"
            source.mkdir()
            book = source / "period.xlsx"
            wb = Workbook()
            ws = wb.active
            ws.append(["=A2*5/12", "=A2*(7/12)", 0.42, "=A2*B2/12"])
            wb.save(book)
            wb.close()
            manifest = root / "period.json"
            manifest.write_text(json.dumps({"schema_version": 1, "checks": [{
                "path": "input/period.xlsx", "sheet": "Sheet", "range": "A1:E1",
                "check": "monthly_proration", "period": {"start": "2023-05-31", "end": "2023-12-31"},
                "source": "Tramo documentado de prueba"
            }]}), encoding="utf-8")
            opts = SimpleNamespace(paths=[str(book)], out=str(root / "out"), manifest=None,
                                   formula_checks=str(manifest), max_features=10, max_rows=1,
                                   max_sheets=1, check_overlaps=False, overlap_limit=10, hash_inputs=False)
            report = run(opts)
            detail, = report["files"][0]["details"]["formula_checks"]
            self.assertEqual(detail["expected_months"], 7)
            self.assertEqual([(c["cell"], c["status"]) for c in detail["proration_cells"]],
                             [("A1", "mismatch"), ("B1", "matches")])
            self.assertEqual(detail["unverified_cells"], ["C1", "D1", "E1"])
            self.assertEqual(sum(i["code"] == "FORMULA_PRORATION_MISMATCH" for i in report["issues"]), 1)

    def test_recognizes_zero_floor_patterns_and_rejects_controls(self):
        for formula in [
            "=IF((O10-O9)*(O20-O28+(O21-O31))<0,0,(O10-O9)*(O20-O28+(O21-O31)))",
            "=if(0 > (SUM(A1,B1)), 0.0, SUM(A1,B1))",
            "=IF(A1>=0,A1,0)",
            "=MAX(0,SUM(A1,B1))",
            "=MAX(A1,0)",
        ]:
            with self.subTest(formula=formula):
                self.assertIsNotNone(zero_floor_pattern(formula))
        for formula in [
            "=A1-B1",
            "=MIN(A1,0)",
            "=IF(A1<0,0,B1)",
            "=IF(A1<1,0,A1)",
            '=IF(A1<0,"0",A1)',
            "=MAX(A1,B1)",
            "=MAX(0,A1)+SUM(B1)",
            "=IF(A1>0,0,A1)",
        ]:
            with self.subTest(formula=formula):
                self.assertIsNone(zero_floor_pattern(formula))

    def test_configured_workbook_checks_preserve_formulas_and_sources(self):
        from openpyxl import Workbook

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "input"
            source.mkdir()
            book = source / "tool.xlsx"
            wb = Workbook()
            ws = wb.active
            ws.title = "Cálculo"
            ws["A1"], ws["B1"], ws["C1"], ws["E1"] = "Título", 0, "=MAX(0,B1)", "=B1-2"
            wb.save(book)
            wb.close()
            before = hashlib.sha256(book.read_bytes()).hexdigest()
            manifest = root / "formula.json"
            rules = [
                {"sheet": "Cálculo", "range": "B1:E1", "check": "expected_formula"},
                {"sheet": "Cálculo", "range": "C1:E1", "check": "zero_floor"},
                {"sheet": "Ausente", "range": "B1", "check": "zero_floor"},
            ]
            manifest.write_text(json.dumps({"schema_version": 1, "checks": [
                {**r, "path": "input/tool.xlsx", "source": "Configuración de prueba"} for r in rules
            ]}), encoding="utf-8")
            opts = SimpleNamespace(paths=[str(book)], out=str(root / "out"), manifest=None,
                                   formula_checks=str(manifest), max_features=10, max_rows=1,
                                   max_sheets=1, check_overlaps=False, overlap_limit=10, hash_inputs=False)
            report = run(opts)
            self.assertEqual(before, hashlib.sha256(book.read_bytes()).hexdigest())
            first, second, third = report["files"][0]["details"]["formula_checks"]
            self.assertEqual(first["constant_cells"], ["B1"])
            self.assertEqual(first["blank_cells"], ["D1"])
            self.assertEqual(first["formulas"], 2)
            self.assertEqual(second["zero_floor_cells"], [{"cell": "C1", "pattern": "MAX_WITH_ZERO"}])
            self.assertEqual(third["status"], "missing_sheet")
            codes = {issue["code"] for issue in report["issues"]}
            self.assertTrue({"EXPECTED_FORMULA_CONSTANT", "EXPECTED_FORMULA_BLANK",
                             "FORMULA_NEGATIVES_CLIPPED_TO_ZERO", "FORMULA_CHECK_NOT_RUN"} <= codes)

    def test_rejects_unbounded_ranges(self):
        with tempfile.TemporaryDirectory() as folder:
            manifest = Path(folder) / "rules.json"
            manifest.write_text(json.dumps({"schema_version": 1, "checks": [{
                "sheet": "S", "range": "A:A", "check": "zero_floor", "path": "a.xlsx", "source": "prueba"
            }]}), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_rules(manifest)

