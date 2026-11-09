import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.soc_metadata import extract_table, verified_formula


class SoilCarbonMetadataTests(unittest.TestCase):
    def test_extracts_only_configured_table_and_preserves_distinct_units(self):
        text = """
Data / Parameter
Other carbon factor
Data unit
tCO2e ha-1
Source of data used
Other source

Data / Parameter
Soil organic carbon factor
Data unit
tCO₂e ha⁻¹
Description
Text mentioning a different unit.
Source of data used
Project data, derived from
image interpretation.
Value (s)
12,34 tCO₂e ha⁻¹ year⁻¹
Indicate what the data are
used for
Baseline
Data / Parameter
Other parameter
Value (s)
999 tCO2e ha-1
"""
        result = extract_table(text, "Soil organic carbon factor")
        self.assertEqual(result["source"], "Project data, derived from image interpretation.")
        self.assertEqual(result["header_unit"], "tCO2e/ha")
        self.assertEqual(result["applied_unit"], "tCO2e/ha/year")
        self.assertEqual(result["applied_value"], 12.34)

    def test_rejects_incomplete_or_ambiguous_pdf_table(self):
        with self.assertRaises(ValueError):
            extract_table("SOCeq\nData unit\ntCO2e ha-1", "SOCeq")
        with self.assertRaises(ValueError):
            extract_table("SOCeq\nSOCeq", "SOCeq")

    def test_verifies_stock_horizon_and_conversion(self):
        for factor in ["=((H7/20)*C14)", "=$C$14*($H$7/20)"]:
            self.assertTrue(verified_formula(factor, "=44/12", "H7", "C14", 20))
        for factor, conversion, years in [
            ("=((H7/20)*C14)", "=44/12", 25),
            ("=((H8/20)*C14)", "=44/12", 20),
            ("=((H7/20)*C14)+1", "=44/12", 20),
            ("=((H7/20)*C14)", "=12/44", 20),
            ("=((H7/20)*C14)", None, 20),
        ]:
            with self.subTest(factor=factor, conversion=conversion, years=years):
                self.assertFalse(verified_formula(factor, conversion, "H7", "C14", years))

