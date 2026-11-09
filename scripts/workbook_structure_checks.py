"""Inventory Excel workbook links and check quoted sheet names in instructions."""
import json
import posixpath
import re
from pathlib import Path
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

if __package__:
    from .formula_checks import formula_tokens
else:
    from formula_checks import formula_tokens

EXTERNAL_REFERENCE = re.compile(r"\[(\d+|[^\[\]]+\.(?:xlsx|xlsm|xlsb|xls|xlam|xltx|xltm))\][^!]*!", re.I)
QUOTED_NAMES = re.compile(r'"([^"\n]+)"|“([^”\n]+)”|«([^»\n]+)»')
MAX_ROWS = 10000
MAX_COLUMNS = 1024


def load_rules(filename):
    if not filename:
        return {}
    from openpyxl.utils.cell import range_boundaries

    manifest = Path(filename).expanduser().resolve()
    data = json.loads(manifest.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or data.get("schema_version") != 1 or not isinstance(data.get("checks"), list):
        raise ValueError("El control de estructura requiere schema_version=1 y una lista checks.")
    rules = {}
    for row in data["checks"]:
        path = (manifest.parent / row["workbook"]).resolve()
        instructions = row.get("instructions", [])
        if (path.suffix.lower() not in {".xlsx", ".xlsm"} or path in rules
                or not row["source"].strip() or not isinstance(instructions, list)):
            raise ValueError("Configura un libro Excel único, su fuente y los rangos de instrucciones.")
        areas = []
        for area in instructions:
            bounds = range_boundaries(area["range"])
            if (None in bounds or not area["sheet"].strip()
                    or not (1 <= bounds[0] <= bounds[2] <= 16384 and 1 <= bounds[1] <= bounds[3] <= 1048576)
                    or (bounds[2]-bounds[0]+1) * (bounds[3]-bounds[1]+1) > 10000):
                raise ValueError("El rango de instrucciones debe estar acotado a 10.000 celdas.")
            areas.append({**area, "bounds": bounds})
        rules[path] = {**row, "instructions": areas}
    return rules


def local_name(tag):
    return tag.rsplit("}", 1)[-1]


def relationship_id(element):
    return next((value for key, value in element.attrib.items() if local_name(key) == "id"), None)


def relationships(archive, part):
    folder, name = posixpath.split(part)
    rel = posixpath.join(folder, "_rels", name+".rels") if part else "_rels/.rels"
    if rel not in archive.namelist():
        return {}
    return {row.attrib["Id"]: row.attrib for row in ET.fromstring(archive.read(rel))}


def part_path(parent, target):
    target = unquote(target)
    if target.startswith("/"):
        return target.lstrip("/")
    return posixpath.normpath(posixpath.join(posixpath.dirname(parent), target))


def external_filename(target):
    path = unquote(urlsplit(target.replace("\\", "/")).path)
    return posixpath.basename(path.rstrip("/")) or None


def registered_links(path):
    """Resolve Excel's one-based external reference index inside the ZIP package."""
    with ZipFile(path) as archive:
        roots = [r for r in relationships(archive, "").values() if r["Type"].endswith("/officeDocument")]
        if len(roots) != 1 or roots[0].get("TargetMode") == "External":
            raise ValueError("No se encontró una parte interna de libro única.")
        part = part_path("", roots[0]["Target"])
        workbook = ET.fromstring(archive.read(part))
        refs = [row for section in workbook if local_name(section.tag) == "externalReferences"
                for row in section if local_name(row.tag) == "externalReference"]
        rels = relationships(archive, part)
        result = {}
        for index, entry in enumerate(refs, 1):
            rel = rels.get(relationship_id(entry), {})
            record = {"index": index, "status": "unresolved", "filename": None}
            result[str(index)] = record
            if not rel.get("Type", "").endswith("/externalLink") or rel.get("TargetMode") == "External":
                continue
            external = part_path(part, rel["Target"])
            if external not in archive.namelist():
                continue
            document = ET.fromstring(archive.read(external))
            book = next((item for item in document if local_name(item.tag) == "externalBook"), None)
            if book is None:
                record["status"] = "other_external_object"
                continue
            target = relationships(archive, external).get(relationship_id(book), {})
            if target.get("Type", "").endswith("/externalLinkPath") and target.get("TargetMode") == "External":
                filename = external_filename(target["Target"])
                if filename:
                    record.update(status="registered_workbook", filename=filename)
        return result


def formula_links(formula):
    return list(dict.fromkeys(
        match.group(1) for value, kind, subtype in formula_tokens(formula)
        if (kind, subtype) == ("OPERAND", "RANGE") for match in EXTERNAL_REFERENCE.finditer(value)
    ))


def inspect_links(wb, registered, path, issues, issue):
    findings, incomplete = [], []
    for ws in wb.worksheets:
        ws.reset_dimensions()
        for index, row in enumerate(ws.iter_rows(), 1):
            if index > MAX_ROWS or len(row) > MAX_COLUMNS:
                incomplete.append(ws.title)
                break
            for cell in row:
                if cell.data_type != "f":
                    continue
                formula = cell.value if isinstance(cell.value, str) else getattr(cell.value, "text", None)
                if not formula or not formula_tokens(formula):
                    incomplete.append(f"{ws.title}!{cell.coordinate}")
                    continue
                for identifier in formula_links(formula):
                    metadata = registered.get(identifier, {})
                    findings.append({"sheet": ws.title, "cell": cell.coordinate, "formula": formula,
                                     "identifier": identifier, "filename": metadata.get("filename") or
                                     (identifier if not identifier.isdigit() else None)})
    for finding in findings:
        label = f"{path} :: {finding['sheet']}!{finding['cell']}"
        target = finding["filename"] or f"índice {finding['identifier']} sin destino de libro resuelto"
        issue(issues, "warning", "EXTERNAL_WORKBOOK_FORMULA_LINK", label, f"Vínculo a {target}.")
    used = {r["identifier"] for r in findings}
    for identifier, metadata in registered.items():
        if metadata["status"] == "registered_workbook" and identifier not in used:
            issue(issues, "info", "EXTERNAL_WORKBOOK_REGISTERED", path,
                  f"Vínculo registrado a {metadata['filename']} sin fórmula localizada en el barrido.")
        elif metadata["status"] == "unresolved":
            issue(issues, "blocked", "EXTERNAL_WORKBOOK_LINK_UNRESOLVED", path,
                  f"El índice externo {identifier} carece de destino de libro resuelto.")
    if incomplete:
        issue(issues, "blocked", "WORKBOOK_LINK_SCAN_PARTIAL", path,
              f"Partes fuera de los límites o con fórmulas no interpretadas: {len(incomplete)}.")
    return findings, incomplete


def inspect_instructions(wb, rules, path, issues, issue):
    from openpyxl.utils.cell import get_column_letter

    results = []
    names = {name.casefold() for name in wb.sheetnames}
    for rule in rules:
        name, address = rule["sheet"], rule["range"]
        label = f"{path} :: {name}!{address}"
        detail = {"sheet": name, "range": address, "citations": []}
        results.append(detail)
        if name not in wb.sheetnames:
            detail["status"] = "blocked"
            issue(issues, "blocked", "INSTRUCTION_SHEET_CHECK_NOT_RUN", label, "No existe la hoja de instrucciones.")
            continue
        left, top, right, bottom = rule["bounds"]
        ws = wb[name]
        for row_index, row in enumerate(ws.iter_rows(min_row=top, max_row=bottom, min_col=left,
                                                     max_col=right, values_only=True), top):
            for col, text in enumerate(row, left):
                if not isinstance(text, str) or text.startswith("="):
                    continue
                cited = dict.fromkeys(next(v.strip() for v in m.groups() if v is not None)
                                      for m in QUOTED_NAMES.finditer(text))
                for sheet in cited:
                    present = sheet.casefold() in names
                    cell = f"{get_column_letter(col)}{row_index}"
                    detail["citations"].append({"cell": cell, "sheet_name": sheet, "exists": present})
                    if not present:
                        issue(issues, "warning", "INSTRUCTIONS_CITE_MISSING_SHEET", f"{path} :: {name}!{cell}",
                              f"La hoja citada «{sheet}» no existe en el libro.")
        detail["status"] = "checked" if detail["citations"] else "no_citations"
        if not detail["citations"]:
            issue(issues, "info", "INSTRUCTION_SHEET_CITATIONS_NOT_FOUND", label,
                  "No se localizaron nombres de hojas entre comillas en el rango configurado.")
    return results


def inspect(path, rule, issues, issue):
    from openpyxl import load_workbook

    with path.open("rb") as stream:
        wb = load_workbook(stream, read_only=True, data_only=False, keep_links=False)
        try:
            try:
                registered = registered_links(path)
            except (BadZipFile, KeyError, ValueError, ET.ParseError) as exc:
                issue(issues, "blocked", "EXTERNAL_LINK_METADATA_UNAVAILABLE", path, str(exc))
                registered = {}
            findings, incomplete = inspect_links(wb, registered, path, issues, issue)
            instructions = inspect_instructions(wb, rule["instructions"], path, issues, issue)
        finally:
            wb.close()
    return {"source": rule["source"], "registered_links": list(registered.values()),
            "formula_links": findings, "partial_scan": incomplete, "instructions": instructions}

