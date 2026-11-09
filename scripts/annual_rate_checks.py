"""Compare explicitly selected annual rates with an inventoried GIS scope."""
import json
import math
from collections import defaultdict
from pathlib import Path


def valid_year(year):
    return type(year) is int and 1 <= year <= 9999


def load_rules(filename):
    if not filename:
        return {}
    from openpyxl.utils.cell import coordinate_to_tuple

    manifest = Path(filename).expanduser().resolve()
    data = json.loads(manifest.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or data.get("schema_version") != 1 or not isinstance(data.get("checks"), list):
        raise ValueError("El control anual requiere schema_version=1 y una lista checks.")
    rules = {}
    for entry in data["checks"]:
        workbook = (manifest.parent / entry["workbook"]).resolve()
        if workbook.suffix.lower() not in {".xlsx", ".xlsm"}:
            raise ValueError("El control anual requiere un libro XLSX o XLSM.")
        for field in ("sheet", "domain", "source", "inventory_source"):
            if not entry[field].strip():
                raise ValueError(f"El control anual requiere {field}.")
        if entry["unit"] != "ha/year":
            raise ValueError("La unidad del control anual debe ser ha/year.")
        rates = entry["rates"]
        if not isinstance(rates, list) or len(rates) < 2 or any(not valid_year(r["year"]) for r in rates):
            raise ValueError("Configura celdas de tasa para al menos dos años.")
        rates = [{"year": r["year"], "cell": r["cell"].upper()} for r in rates]
        coords = [coordinate_to_tuple(r["cell"]) for r in rates]
        if len({r["year"] for r in rates}) != len(rates) or len(set(coords)) != len(rates):
            raise ValueError("Cada tasa debe tener un año y una celda distintos.")
        if any(not (1 <= row <= 1048576 and 1 <= col <= 16384) for row, col in coords):
            raise ValueError("Celda de tasa fuera de límites.")
        inventory = entry["inventory"]
        if not isinstance(inventory, list):
            raise ValueError("inventory debe ser una lista de capas del ámbito declarado.")
        layers = []
        for layer in inventory:
            if not valid_year(layer["year"]) or layer["kind"] not in {"coverage_snapshot", "annual_loss"}:
                raise ValueError("Cada capa requiere año y tipo coverage_snapshot o annual_loss.")
            path = (manifest.parent / layer["path"]).resolve()
            layers.append({**layer, "path": str(path)})
        rules.setdefault(workbook, []).append({**entry, "rates": rates, "inventory": layers})
    return rules


def inspect(path, rules, issues, issue):
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True, data_only=True, keep_links=False)
    results = []
    try:
        for rule in rules:
            label = f"{path} :: {rule['sheet']} :: {rule['domain']}"
            detail = {k: rule[k] for k in ("sheet", "domain", "unit", "source", "inventory_source", "inventory")}
            results.append(detail)
            missing_files = [layer["path"] for layer in rule["inventory"] if not Path(layer["path"]).is_file()]
            if rule["sheet"] not in wb.sheetnames or missing_files:
                detail.update(status="blocked", missing_inventory_files=missing_files)
                issue(issues, "blocked", "ANNUAL_RATE_CHECK_NOT_RUN", label,
                      "Falta la hoja o no se encontró un archivo declarado en el inventario.")
                continue
            ws = wb[rule["sheet"]]
            rates, groups, missing_cells = [], defaultdict(list), []
            detail["rates"] = rates
            for selection in rule["rates"]:
                year, cell = selection["year"], selection["cell"]
                value = ws[cell].value
                if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
                    missing_cells.append(cell)
                    continue
                layers = [layer for layer in rule["inventory"] if layer["year"] == year]
                support = ("annual_loss_listed" if any(layer["kind"] == "annual_loss" for layer in layers)
                           else "coverage_only" if layers else "not_listed")
                rate = {**selection, "value": value, "inventory_status": support}
                rates.append(rate)
                groups[value].append(rate)
            if missing_cells:
                detail.update(status="blocked", unreadable_cells=missing_cells)
                issue(issues, "blocked", "ANNUAL_RATE_CHECK_NOT_RUN", label,
                      f"Celdas sin tasa numérica almacenada o cacheada: {', '.join(missing_cells)}.")
                continue
            repeated = []
            for value, group in groups.items():
                if len(group) < 2:
                    continue
                unsupported = [r["year"] for r in group if r["inventory_status"] != "annual_loss_listed"]
                repeated.append({"value": value, "years": [r["year"] for r in group],
                                 "years_without_annual_loss_listed": unsupported})
                if unsupported:
                    locations = ", ".join(f"{r['year']} ({r['cell']})" for r in group)
                    issue(issues, "warning", "REPEATED_ANNUAL_RATE_WITHOUT_CARTOGRAPHIC_SUPPORT", label,
                          f"Tasa repetida de {value:g} ha/año en {locations}. El inventario no lista "
                          f"pérdida anual para {', '.join(map(str, unsupported))}. "
                          f"Fuente de tasas: {rule['source']}. Inventario: {rule['inventory_source']}.")
            detail.update(status="checked", repeated_rates=repeated)
    finally:
        wb.close()
    return results

