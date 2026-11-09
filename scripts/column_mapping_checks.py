"""Check two labelled Excel columns against direct and crossed model mappings."""
import json
import math
import re
from collections import Counter
from datetime import date
from pathlib import Path


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def load_rules(filename):
    if not filename:
        return {}
    from openpyxl.utils.cell import column_index_from_string

    manifest = Path(filename).expanduser().resolve()
    payload = json.loads(manifest.read_text(encoding="utf-8-sig"))
    if not isinstance(payload, dict) or payload.get("schema_version") != 1 or not isinstance(payload.get("checks"), list):
        raise ValueError("El cotejo de columnas requiere schema_version=1 y una lista checks.")
    rules = {}
    for rule in payload["checks"]:
        book = (manifest.parent / rule["workbook"]).resolve()
        tolerance = rule["absolute_tolerance"]
        if (book.suffix.lower() not in {".xlsx", ".xlsm"} or not rule["source"].strip()
                or not rule["unit"].strip() or not finite(tolerance) or tolerance < 0):
            raise ValueError("El cotejo requiere un libro, unidad, fuente y tolerancia válida.")
        table, model = dict(rule["table"]), dict(rule["model"])
        for item in (table, model):
            if not item["sheet"].strip():
                raise ValueError("Indica las hojas de la tabla y el modelo.")
        for name in ("year_column", "baseline_column", "project_column"):
            table[name] = column_index_from_string(table[name].upper())
        model["first_column"] = column_index_from_string(model["first_column"].upper())
        header, start, end = (table[k] for k in ("header_row", "first_row", "last_row"))
        rows = [header, start, end, *(model[k] for k in ("year_row", "baseline_row", "project_row"))]
        if (any(type(n) is not int or not 1 <= n <= 1048576 for n in rows)
                or not header < start <= end or not 1 <= end-start+1 <= 1024
                or model["first_column"] + end-start > 16384
                or max(table[k] for k in ("year_column", "baseline_column", "project_column")) > 16384
                or len({table[k] for k in ("year_column", "baseline_column", "project_column")}) != 3
                or len(set(rows[3:])) != 3):
            raise ValueError("El cotejo requiere rangos acotados y filas y columnas de rol distintas.")
        labels = [normalize(table[k]) for k in ("baseline_header", "project_header")]
        if not all(labels) or labels[0] == labels[1]:
            raise ValueError("Configura dos encabezados de escenario distintos.")
        rules.setdefault(book, []).append({**rule, "table": table, "model": model})
    return rules


def normalize(value):
    return " ".join(value.casefold().split()) if isinstance(value, str) else ""


def year(value):
    if isinstance(value, date):
        return value.year
    if finite(value) and value == int(value) and 1900 <= value <= 9999:
        return int(value)
    if isinstance(value, str):
        found = set(re.findall(r"(?<!\d)(?:19|20)\d{2}(?!\d)", value))
        if len(found) == 1:
            return int(found.pop())
    return None


def row_status(table, model, tolerance):
    if not all(finite(v) for v in (*table, *model)):
        return "unavailable"
    direct = all(abs(a-b) <= tolerance for a,b in zip(table, model))
    crossed = all(abs(a-b) <= tolerance for a,b in zip(table, model[::-1]))
    if direct and crossed:
        return "ambiguous"
    if direct:
        return "direct"
    return "inverted" if crossed else "different"


def compare_rule(book, rule):
    from openpyxl.utils.cell import get_column_letter

    table, model = rule["table"], rule["model"]
    if any(spec["sheet"] not in book.sheetnames for spec in (table, model)):
        raise ValueError("Falta la hoja de la tabla o la hoja del modelo.")
    ws, ms = book[table["sheet"]], book[model["sheet"]]
    keys = ("baseline", "project")
    headers = {key: ws.cell(table["header_row"], table[key+"_column"]).value for key in keys}
    if any(normalize(headers[k]) != normalize(table[k+"_header"]) for k in keys):
        raise ValueError("Los encabezados de la tabla no coinciden con los roles configurados.")
    count = table["last_row"] - table["first_row"] + 1
    first = model["first_column"]
    model_rows = {name: next(ms.iter_rows(min_row=model[name+"_row"], max_row=model[name+"_row"],
                                          min_col=first, max_col=first+count-1, values_only=True))
                  for name in ("year", *keys)}
    columns = [table[k+"_column"] for k in ("year", *keys)]
    table_rows = ws.iter_rows(min_row=table["first_row"], max_row=table["last_row"],
                             max_col=max(columns), values_only=True)
    comparisons = []
    seen = set()
    for offset in range(count):
        table_row = next(table_rows, (None,) * max(columns))
        table_year, baseline, project = (table_row[col-1] for col in columns)
        period = year(table_year)
        model_period = year(model_rows["year"][offset])
        if period is None or period != model_period or period in seen:
            raise ValueError("Los años de la tabla y el modelo deben coincidir uno a uno y sin repeticiones.")
        seen.add(period)
        model_values = tuple(model_rows[k][offset] for k in keys)
        table_values = (baseline, project)
        status = row_status(table_values, model_values, rule["absolute_tolerance"])
        comparisons.append({"year": period, "status": status,
            "table": {k: {"cell": f"{get_column_letter(table[k+'_column'])}{table['first_row']+offset}",
                          "value": v if finite(v) else None} for k,v in zip(keys, table_values)},
            "model": {k: {"cell": f"{get_column_letter(first+offset)}{model[k+'_row']}",
                          "value": v if finite(v) else None} for k,v in zip(keys, model_values)}})
    return headers, comparisons


def inspect(path, rules, issues, issue):
    from openpyxl import load_workbook

    results = []
    wb = load_workbook(path, read_only=True, data_only=True, keep_links=False)
    try:
        for rule in rules:
            label = f"{path} :: {rule['table']['sheet']}"
            detail = {k: rule[k] for k in ("table", "model", "source", "unit", "absolute_tolerance")}
            results.append(detail)
            try:
                headers, rows = compare_rule(wb, rule)
            except (ValueError, StopIteration) as exc:
                detail.update(status="blocked", reason=str(exc) or "Faltan filas del modelo.")
                issue(issues, "blocked", "COLUMN_MAPPING_NOT_RUN", label, detail["reason"])
                continue
            counts = Counter(row["status"] for row in rows)
            status = "compared"
            if counts["inverted"]:
                complete = counts["inverted"] + counts["ambiguous"] == len(rows)
                status = "inverted" if complete else "partially_inverted"
                issue(issues, "warning", "SCENARIO_COLUMNS_INVERTED" if complete else "SCENARIO_ROWS_INVERTED",
                      label, f"{counts['inverted']}/{len(rows)} periodos solo coinciden con el cruce "
                      f"línea base ↔ proyecto. Ambiguos: {counts['ambiguous']}. Fuente: {rule['source']}.")
            if counts["unavailable"]:
                issue(issues, "blocked", "COLUMN_MAPPING_VALUES_UNAVAILABLE", label,
                      f"{counts['unavailable']} periodos carecen de valores numéricos almacenados o cacheados.")
            if counts["different"]:
                issue(issues, "warning", "SCENARIO_COLUMN_VALUES_DIFFER", label,
                      f"{counts['different']} periodos difieren tanto en el cotejo directo como en el cruzado.")
            detail.update(status=status, headers=headers, counts=dict(counts), comparisons=rows)
    finally:
        wb.close()
    return results

