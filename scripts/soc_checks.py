"""Read-only SOC accounting checks for explicitly mapped workbook cells."""
import json
import math
from pathlib import Path

if __package__:
    from . import soc_metadata
    from .class_area_checks import checked_cells
    from .formula_checks import monthly_factor
else:
    import soc_metadata
    from class_area_checks import checked_cells
    from formula_checks import monthly_factor

FIELDS = {
    "annual_cos": ("factor", "applied"),
    "initial_cohort": ("baseline_area", "carried_area", "baseline_proration", "monitored_area"),
    "reported_equation": ("modeled_total",),
    "factor_metadata": ("stock", "stock_metadata", "conversion", "factor"),
}


def number(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def ref(cell):
    if not cell["sheet"].strip():
        raise ValueError("Cada referencia COS requiere hoja y celda.")
    return {"sheet": cell["sheet"], "cell": checked_cells([cell["cell"]])[0]}


def load_rules(filename):
    if not filename:
        return {}
    manifest = Path(filename).expanduser().resolve()
    raw = json.loads(manifest.read_text(encoding="utf-8-sig"))
    if not isinstance(raw, dict) or raw.get("schema_version") != 1 or not isinstance(raw.get("checks"), list):
        raise ValueError("El control COS requiere schema_version=1 y una lista checks.")
    rules = {}
    for row in raw["checks"]:
        book = (manifest.parent / row["workbook"]).resolve()
        kind = row["check"]
        if (book.suffix.lower() not in {".xlsx", ".xlsm"} or kind not in FIELDS
                or not row["label"].strip() or not row["source"].strip() or not number(row["absolute_tolerance"])):
            raise ValueError("Cada regla COS requiere libro, control, etiqueta, fuente y tolerancia.")
        normalized = {**row, **{k: ref(row[k]) for k in FIELDS[kind]}}
        if kind == "annual_cos":
            areas = [ref(c) for c in row["areas"]]
            if not areas or len({(c["sheet"], c["cell"]) for c in areas}) != len(areas):
                raise ValueError("Configura celdas de superficie únicas para la reconstrucción COS.")
            normalized["areas"] = areas
        elif kind == "reported_equation" and not number(row["reported_tco2e"]):
            raise ValueError("La emisión de la ecuación documentada debe ser numérica y no negativa.")
        elif kind == "factor_metadata":
            report = row["report"]
            path = (manifest.parent / report["path"]).resolve()
            if (path.suffix.lower() != ".pdf" or len({normalized[k]["sheet"] for k in FIELDS[kind]}) != 1
                    or any(type(report[k]) is not int or report[k] < 1 for k in ("page", "duration_page"))
                    or not all(report[k].strip() for k in ("heading", "duration_heading"))):
                raise ValueError("El cotejo SOCeq requiere PDF, páginas, encabezados y celdas en una sola hoja.")
            normalized["report"] = {**report, "path": path}
        rules.setdefault(book, []).append(normalized)
    return rules


def read_cell(formulas, values, location):
    sheet, coordinate = location["sheet"], location["cell"]
    if sheet not in values.sheetnames:
        raise ValueError(f"No existe la hoja {sheet}.")
    value = values[sheet][coordinate].value
    raw = formulas[sheet][coordinate]
    if not number(value):
        raise ValueError(f"{sheet}!{coordinate} carece de valor numérico no negativo almacenado o cacheado.")
    return {**location, "value": value, "formula": raw.value if raw.data_type == "f" and isinstance(raw.value, str) else None}


def check_rule(rule, read):
    kind = rule["check"]
    cells = {field: read(rule[field]) for field in FIELDS[kind]}
    tol = rule["absolute_tolerance"]
    if kind == "annual_cos":
        areas = [read(a) for a in rule["areas"]]
        cells["areas"] = areas
        expected = math.fsum(a["value"] for a in areas) * cells["factor"]["value"]
        recorded = cells["applied"]["value"]
        delta = expected - recorded
        code = None
        if abs(delta) > tol:
            code = "SOC_APPLIED_ZERO_WITH_POSITIVE_RECONSTRUCTION" if recorded == 0 else "SOC_RECONSTRUCTION_MISMATCH"
        return ({"cells": cells, "expected_tco2e": expected, "applied_tco2e": recorded,
                 "expected_minus_applied_tco2e": delta}, code,
                f"COS reconstruido {expected:.6f} tCO2e; aplicado {recorded:.6f} tCO2e; diferencia {delta:+.6f}.")
    if kind == "initial_cohort":
        expression = cells["baseline_proration"]["formula"]
        months = monthly_factor(expression) if expression else None
        if months is None or not 0 < months < 12:
            raise ValueError("No se verificó un factor literal de tramo parcial en la celda de línea base.")
        full, carried = cells["baseline_area"]["value"], cells["carried_area"]["value"]
        prorated = full * float(months) / 12
        excess = carried - prorated
        # The monitored area is shown for context, not treated as the same scenario's area.
        code = "SOC_BASELINE_COHORT_CARRIED_UNPRORATED" if abs(carried-full) <= tol and excess > tol else None
        return ({"cells": cells, "months_in_baseline_emissions": str(months), "full_baseline_area_ha": full,
                 "carried_area_ha": carried, "baseline_area_if_prorated_ha": prorated},
                code, f"La emisión inicial usa {months}/12. La cohorte arrastrada es {carried:.6f} ha; "
                f"la cohorte inicial completa es {full:.6f} ha y su prorrateo sería {prorated:.6f} ha.")
    modeled, documented = cells["modeled_total"]["value"], rule["reported_tco2e"]
    delta = modeled - documented
    return ({"cells": cells, "reported_equation_tco2e": documented, "modeled_total_tco2e": modeled,
             "modeled_minus_equation_tco2e": delta},
            "SOC_REPORTED_EQUATION_TOTAL_MISMATCH" if abs(delta) > tol else None,
            f"Ecuación del informe {documented:.6f} tCO2e; total ToolC {modeled:.6f} tCO2e; diferencia {delta:+.6f}.")


def inspect(path, rules, issues, issue):
    from openpyxl import load_workbook

    results = []
    with path.open("rb") as formula_stream, path.open("rb") as cache_stream:
        formulas = load_workbook(formula_stream, read_only=True, data_only=False, keep_links=False)
        cache = load_workbook(cache_stream, read_only=True, data_only=True, keep_links=False)
        try:
            for rule in rules:
                label = f"{path} :: {rule['label']}"
                record = {k: rule[k] for k in ("check", "label", "source", "absolute_tolerance")}
                results.append(record)
                try:
                    if rule["check"] == "factor_metadata":
                        record.update(soc_metadata.compare(
                            rule, formulas, lambda c: read_cell(formulas, cache, c), issues, issue, label
                        ))
                        continue
                    detail, code, message = check_rule(rule, lambda c: read_cell(formulas, cache, c))
                except (OSError, ValueError, OverflowError) as exc:
                    record.update(status="blocked", reason=str(exc))
                    issue(issues, "blocked", "SOC_CHECK_NOT_RUN", label, str(exc))
                    continue
                status = "flagged" if code else ("checked" if rule["check"] == "initial_cohort" else "matches")
                record.update(detail, status=status)
                if code:
                    issue(issues, "warning", code, label, f"{message} Fuente: {rule['source']}.")
        finally:
            cache.close()
            formulas.close()
    return results

