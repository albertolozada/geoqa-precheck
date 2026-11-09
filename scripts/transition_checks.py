"""Check whether a positive mapped transition is traceable to either ToolC component."""
import re


def has_additive_reference(formula, anchor):
    """Accept a direct same-sheet reference or a sum of simple positive terms."""
    if not isinstance(formula, str) or not formula.startswith("="):
        return False
    body = re.sub(r"\s+", "", formula[1:]).upper().replace("$", "")
    if body.startswith("SUM(") and body.endswith(")"):
        terms = body[4:-1].split(",")
    else:
        terms = body.split("+")
    return (terms.count(anchor) == 1
            and all(re.fullmatch(r"(?:[A-Z]{1,3}[1-9][0-9]*|[0-9]+(?:\.[0-9]+)?)", term)
                    for term in terms))


def inspect(rule, gis_ha, nonnegative, issues, issue, label):
    from openpyxl import load_workbook

    scale = 10000 if rule["excel_unit"] == "m2" else 1
    tolerance = rule["absolute_tolerance_ha"]
    components = {}
    with rule["workbook"].open("rb") as stored, rule["workbook"].open("rb") as cached:
        formulas = load_workbook(stored, read_only=True, data_only=False, keep_links=False)
        values = load_workbook(cached, read_only=True, data_only=True, keep_links=False)
        try:
            if rule["sheet"] not in formulas.sheetnames:
                raise ValueError("No existe la hoja de Excel configurada para la transición.")
            ws, numeric = formulas[rule["sheet"]], values[rule["sheet"]]
            for name, config in rule["transition_accounting"].items():
                anchor = config["transition_cell"]
                anchor_value = numeric[anchor].value if anchor else None
                anchor_ha = anchor_value / scale if nonnegative(anchor_value) else None
                cells, links, unavailable = [], [], []
                for cell in config["cells"]:
                    stored_cell = ws[cell]
                    value = numeric[cell].value
                    available = nonnegative(value)
                    cells.append({"cell": cell, "area_ha": value / scale if available else None,
                                  "formula": stored_cell.value if stored_cell.data_type == "f"
                                  and isinstance(stored_cell.value, str) else None})
                    if not available:
                        unavailable.append(cell)
                    elif anchor and (cell == anchor or has_additive_reference(stored_cell.value, anchor)):
                        links.append(cell)
                if unavailable:
                    status = "blocked"
                elif (anchor_ha is not None and gis_ha > tolerance and abs(anchor_ha - gis_ha) <= tolerance
                      and all(numeric[c].value / scale >= anchor_ha for c in links) and links):
                    status = "traceable"
                elif all(c["area_ha"] == 0 for c in cells):
                    status = "zero_applied"
                else:
                    status = "not_traceable"
                components[name] = {"status": status, "cells": cells, "transition_cell": anchor,
                                    "transition_cell_ha": anchor_ha, "direct_links": links,
                                    "unavailable_cells": unavailable}
        finally:
            values.close()
            formulas.close()

    traces = sum(len(c["direct_links"]) for c in components.values() if c["status"] == "traceable")
    blocked = any(c["status"] == "blocked" for c in components.values())
    if gis_ha <= tolerance:
        status = "no_material_transition"
    elif traces > 1:
        status = "possible_multiple_allocation"
        issue(issues, "warning", "TRANSITION_POSSIBLE_MULTIPLE_ALLOCATION", label,
              f"{gis_ha:.6f} ha en SIG tienen {traces} vínculos directos a celdas de aplicación.")
    elif blocked:
        status = "blocked"
        issue(issues, "blocked", "TRANSITION_ACCOUNTING_NOT_VERIFIED", label,
              "Hay celdas de aplicación sin valor numérico almacenado o cacheado.")
    elif traces == 1:
        status = "traceable"
    else:
        status = "not_traceable"
        states = f"bosque {components['forest']['status']}; manglar {components['mangrove']['status']}"
        issue(issues, "warning", "TRANSITION_ACCOUNTING_NOT_TRACEABLE", label,
              f"{gis_ha:.6f} ha en SIG sin asignación directa verificable en las celdas configuradas "
              f"({states}). Referencia: {rule['source']}.")
    return {"status": status, "accounting_components": components}

