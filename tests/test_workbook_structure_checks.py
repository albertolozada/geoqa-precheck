import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from xml.etree import ElementTree as ET
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.precheck import run
from scripts.workbook_structure_checks import formula_links


class WorkbookStructureTests(unittest.TestCase):
    def test_formula_reference_distinguishes_text_and_internal_references(self):
        self.assertEqual(formula_links("=+[1]Data!A1"), ["1"])
        self.assertEqual(formula_links("='[Rates.xlsx]Inputs'!$B$2"), ["RATES.XLSX"])
        for formula in ['="[1]Data!A1"', "=SUM(Table1[Amount])", "='Local'!B1"]:
            self.assertEqual(formula_links(formula), [], formula)

    def test_resolves_package_link_and_checks_quoted_sheet_names(self):
        from openpyxl import Workbook

        main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
        rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
        package = "http://schemas.openxmlformats.org/package/2006/relationships"
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            inputs = root / "input"
            inputs.mkdir()
            book = inputs / "tool.xlsx"
            draft = root / "draft.xlsx"
            wb = Workbook()
            ws = wb.active
            ws.title = "Instrucciones"
            ws["C7"] = 'Abra "Existe", «Ausente» y “Otro”.'
            data = wb.create_sheet("Existe")
            data["A1"] = "=+[1]Data!A1"
            data["B1"] = '="[1]Data!A1"'
            wb.save(draft)
            wb.close()
            with ZipFile(draft) as original, ZipFile(book, "w") as patched:
                for name in original.namelist():
                    payload = original.read(name)
                    if name == "xl/workbook.xml":
                        xml = ET.fromstring(payload)
                        refs = ET.SubElement(xml, f"{{{main}}}externalReferences")
                        ET.SubElement(refs, f"{{{main}}}externalReference", {f"{{{rel}}}id": "rId999"})
                        payload = ET.tostring(xml)
                    if name == "xl/_rels/workbook.xml.rels":
                        xml = ET.fromstring(payload)
                        ET.SubElement(xml, f"{{{package}}}Relationship", {
                            "Id": "rId999", "Type": rel + "/externalLink", "Target": "externalLinks/externalLink1.xml"
                        })
                        payload = ET.tostring(xml)
                    patched.writestr(name, payload)
                patched.writestr("xl/externalLinks/externalLink1.xml",
                    f'<externalLink xmlns="{main}" xmlns:r="{rel}"><externalBook r:id="rId1"/></externalLink>')
                patched.writestr("xl/externalLinks/_rels/externalLink1.xml.rels",
                    f'<Relationships xmlns="{package}"><Relationship Id="rId1" Type="{rel}/externalLinkPath" '
                    'Target="file:///nonexistent/External%20Tool.xlsx" TargetMode="External"/></Relationships>')
            before = book.read_bytes()
            manifest = root / "checks.json"
            manifest.write_text(json.dumps({"schema_version": 1, "checks": [{
                "workbook": "input/tool.xlsx", "source": "fixture",
                "instructions": [{"sheet": "Instrucciones", "range": "C7"}]
            }]}), encoding="utf-8")
            opts = SimpleNamespace(paths=[str(book)], out=str(root / "out"), manifest=None,
                                   workbook_structure_checks=str(manifest), max_features=10, max_rows=1,
                                   max_sheets=1, check_overlaps=False, overlap_limit=10, hash_inputs=False)
            report = run(opts)
            result = report["files"][0]["details"]["workbook_structure_checks"]
            link, = result["formula_links"]
            self.assertEqual((link["sheet"], link["cell"], link["filename"]), ("Existe", "A1", "External Tool.xlsx"))
            self.assertEqual(result["registered_links"][0]["status"], "registered_workbook")
            citations = result["instructions"][0]["citations"]
            self.assertEqual({c["sheet_name"]: c["exists"] for c in citations},
                             {"Existe": True, "Ausente": False, "Otro": False})
            self.assertEqual(sum(i["code"] == "INSTRUCTIONS_CITE_MISSING_SHEET" for i in report["issues"]), 2)
            self.assertEqual(before, book.read_bytes())

