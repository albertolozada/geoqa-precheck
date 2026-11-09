"""Compare documented area parameters with the Excel cells that apply them."""
import json
import math
from datetime import date
from pathlib import Path

UNITS = {"ha": ("area", 1), "m2": ("area", 10000),
         "ha/year": ("annual_rate", 1), "m2/year": ("annual_rate", 10000)}


def nonnegative(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def checked_period(period):
    if period is None:
        return None
    start, end = (date.fromisoformat(period[k]) for k in ("start", "end"))
    if end < start:
        raise ValueError("El fin del periodo del parámetro es anterior al inicio.")
    return {"start": start.isoformat(), "end": end.isoformat()}


def load_rules(filename):
    if not filename:
        return {}
    from openpyxl.utils.cell import coordinate_to_tuple

    manifest = Path(filename).expanduser().resolve()
    data = json.loads(manifest.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or data.get("schema_version") != 1 or not isinstance(data.get("checks"), list):
        raise ValueError("El control de parámetros requiere schema_version=1 y una lista checks.")
    rules = {}
    for rule in data["checks"]:
        book = (manifest.parent / rule["workbook"]).resolve()
        if book.suffix.lower() not in {".xlsx", ".xlsm"}:
            raise ValueError("El control de parámetros requiere un libro Excel.")
        ref = rule["documented"]
        if not ref["id"].strip() or not ref["source"].strip() or not nonnegative(ref["value"]):
            raise ValueError("El parámetro documentado requiere ID, fuente y un valor numérico no negativo.")
        if ref["unit"] not in UNITS or not nonnegative(rule["absolute_tolerance"]):
            raise ValueError("Indica una unidad de área o tasa y una tolerancia numérica no negativa.")
        targets = rule["targets"]
        if not isinstance(targets, list) or not targets:
            raise ValueError("Indica al menos una celda de Excel para el parámetro.")
        normalized = []
        seen = set()
        for target in targets:
            cell = target["cell"].upper()
            row, col = coordinate_to_tuple(cell)
            key = (target["sheet"], row, col)
            if (not target["sheet"].strip() or not target["source"].strip() or target["unit"] not in UNITS
                    or not (1 <= row <= 1048576 and 1 <= col <= 16384) or key in seen):
                raise ValueError("Cada celda de parámetro requiere hoja, ubicación única, unidad y fuente.")
            seen.add(key)
            period = checked_period(target["period"])
            if period is None:
                raise ValueError("Indica el periodo de cada uso en Excel.")
            normalized.append({**target, "cell": cell, "period": period})
        rules.setdefault(book, []).append({**rule, "documented": {**ref, "period": checked_period(ref["period"])},
                                          "targets": normalized})
    return rules


def inspect(path, rules, issues, issue):
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True, data_only=True, keep_links=False)
    results = []
    try:
        for rule in rules:
            ref = rule["documented"]
            tolerance = rule["absolute_tolerance"]
            comparisons = []
            results.append({"documented": ref, "absolute_tolerance": tolerance, "comparisons": comparisons})
            ref_dimension, ref_scale = UNITS[ref["unit"]]
            for target in rule["targets"]:
                label = f"{path} :: {target['sheet']}!{target['cell']} ↔ {ref['id']}"
                record = {**target}
                comparisons.append(record)
                value = wb[target["sheet"]][target["cell"]].value if target["sheet"] in wb.sheetnames else None
                if not nonnegative(value):
                    record.update(status="blocked")
                    issue(issues, "blocked", "PARAMETER_VALUE_UNAVAILABLE", label,
                          "La hoja o el valor numérico almacenado o cacheado no está disponible.")
                    continue
                dimension, scale = UNITS[target["unit"]]
                unit_status = "compatible" if ref_dimension == dimension else "different_basis"
                period_status = ("not_documented" if ref["period"] is None else
                                 "matches" if ref["period"] == target["period"] else "different_period")
                comparable = unit_status == "compatible" and period_status == "matches"
                delta = value / scale - ref["value"] / ref_scale
                exceeds = abs(delta) > tolerance
                record.update(status="compared" if comparable else "nominal_only", excel_value=value,
                              unit_status=unit_status, period_status=period_status,
                              delta=delta, delta_basis="comparable" if comparable else "nominal",
                              exceeds_tolerance=exceeds)
                if unit_status != "compatible":
                    issue(issues, "warning", "PARAMETER_UNIT_BASIS_MISMATCH", label,
                          f"El parámetro se documenta en {ref['unit']}; el uso en Excel corresponde a {target['unit']}.")
                if period_status != "matches":
                    issue(issues, "warning", "PARAMETER_PERIOD_NOT_DOCUMENTED" if ref["period"] is None
                          else "PARAMETER_PERIOD_MISMATCH", label,
                          f"Periodo del parámetro: {ref['period'] or 'sin fechas atribuibles al valor'}. "
                          f"Periodo en Excel: {target['period']['start']} a {target['period']['end']}.")
                if exceeds:
                    code = "PARAMETER_VALUE_MISMATCH" if comparable else "PARAMETER_NOMINAL_VALUE_MISMATCH"
                    qualifier = "Diferencia" if comparable else "Diferencia nominal, sin equivalencia de base o periodo"
                    issue(issues, "warning", code, label,
                          f"Documento: {ref['value']:g} {ref['unit']}; Excel: {value:g} {target['unit']}. "
                          f"{qualifier} (Excel menos documento): {delta:+.6f}, "
                          "tras normalizar la escala de superficie.")
    finally:
        wb.close()
    return results

