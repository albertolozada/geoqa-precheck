"""Reconcile explicitly mapped GIS class totals with Excel cells."""
import json
import math
from numbers import Real
from pathlib import Path


def nonnegative(value):
    return (isinstance(value, Real) and not isinstance(value, bool)
            and math.isfinite(value) and value >= 0)


def checked_cells(cells):
    from openpyxl.utils.cell import coordinate_to_tuple, get_column_letter

    if not isinstance(cells, list) or not cells:
        raise ValueError("Indica al menos una celda de Excel.")
    coordinates = [coordinate_to_tuple(cell.upper()) for cell in cells]
    if any(not (1 <= row <= 1048576 and 1 <= col <= 16384) for row, col in coordinates):
        raise ValueError("Celda de Excel fuera de límites.")
    if len(set(coordinates)) != len(coordinates):
        raise ValueError("Hay celdas de Excel repetidas en la misma comparación.")
    return [f"{get_column_letter(col)}{row}" for row, col in coordinates]


def load_rules(filename):
    if not filename:
        return {}
    manifest = Path(filename).expanduser().resolve()
    payload = json.loads(manifest.read_text(encoding="utf-8-sig"))
    if not isinstance(payload, dict) or payload.get("schema_version") != 1 or not isinstance(payload.get("checks"), list):
        raise ValueError("La conciliación requiere schema_version=1 y una lista checks.")
    rules = {}
    for rule in payload["checks"]:
        path = (manifest.parent / rule["vector"]).resolve()
        book = (manifest.parent / rule["workbook"]).resolve()
        if path.suffix.lower() not in {".shp", ".gpkg", ".geojson"} or book.suffix.lower() not in {".xlsx", ".xlsm"}:
            raise ValueError("La conciliación requiere un vector compatible y un libro Excel.")
        layer = rule.get("layer")
        if path.suffix.lower() == ".gpkg" and not layer:
            raise ValueError("La conciliación de un GeoPackage requiere el nombre de la capa.")
        if path.suffix.lower() != ".gpkg" and layer is not None:
            raise ValueError("Indica layer únicamente para GeoPackage.")
        area = rule["area"]
        if area["method"] not in {"attribute", "geometry"}:
            raise ValueError("area.method debe ser attribute o geometry.")
        if area["method"] == "attribute" and (not area["field"].strip() or area["unit"] not in {"ha", "m2"}):
            raise ValueError("La superficie por atributo requiere campo y unidad ha o m2.")
        if rule["excel_unit"] not in {"ha", "m2"}:
            raise ValueError("La unidad de Excel debe ser ha o m2.")
        if not all(rule[k].strip() for k in ("class_field", "sheet", "source")):
            raise ValueError("La conciliación requiere campo de clase, hoja y fuente.")
        if ("class_value" in rule) == ("class_values" in rule):
            raise ValueError("Indica class_value o class_values.")
        values = rule["class_values"] if "class_values" in rule else [rule["class_value"]]
        if (not isinstance(values, list) or not values
                or any(not (isinstance(v, str) and v.strip() or nonnegative(v)) for v in values)
                or len(set(values)) != len(values)):
            raise ValueError("Las clases deben ser textos o códigos numéricos no negativos y únicos.")
        tolerance = rule.get("absolute_tolerance_ha")
        if tolerance is not None and not nonnegative(tolerance):
            raise ValueError("La tolerancia en ha debe ser finita y no negativa.")
        normalized = {**rule, "workbook": book, "class_values": values}
        if "transition_accounting" in rule:
            config = rule["transition_accounting"]
            if "cell" in rule or "cells" in rule or set(config) != {"forest", "mangrove"} or tolerance is None:
                raise ValueError("El control de transición requiere los componentes forest y mangrove y una tolerancia.")
            components = {}
            for name, component in config.items():
                cells = checked_cells(component["cells"])
                anchor = component.get("transition_cell")
                components[name] = {"cells": cells, "transition_cell": checked_cells([anchor])[0] if anchor else None}
            if set(components["forest"]["cells"]) & set(components["mangrove"]["cells"]):
                raise ValueError("Las celdas de aplicación de bosque y manglar deben ser distintas.")
            normalized["transition_accounting"] = components
        else:
            if ("cell" in rule) == ("cells" in rule):
                raise ValueError("Indica cell o cells.")
            normalized["cells"] = checked_cells(rule["cells"] if "cells" in rule else [rule["cell"]])
            if "cell" in rule:
                normalized["cell"] = normalized["cells"][0]
        rules.setdefault(path, []).append(normalized)
    return rules


def area_total(frame, rule, partial, arcgis, layer_stats, check_overlaps, area_ha):
    field = rule["class_field"]
    if partial:
        raise ValueError("La lectura de la capa es parcial.")
    if field not in frame.columns or field == frame.geometry.name:
        raise ValueError(f"No existe el campo de clase {field}.")
    classes = frame[field]
    if classes.isna().any() or any(isinstance(v, str) and not v.strip() for v in classes):
        raise ValueError("Hay entidades sin clase asignada.")
    selected = frame.loc[classes.isin(rule["class_values"])]
    missing = [value for value in rule["class_values"] if not (selected[field] == value).any()]
    if missing:
        raise ValueError(f"No se encontraron entidades de las clases: {missing}.")
    geom = selected.geometry
    area = rule["area"]
    if area["method"] == "attribute":
        area_field = area["field"]
        if area_field not in selected.columns or area_field == selected.geometry.name:
            raise ValueError(f"No existe el campo de superficie {area_field}.")
        values = selected[area_field]
        if not all(nonnegative(v) for v in values):
            raise ValueError("Hay superficies de atributo ausentes, negativas o no numéricas.")
        scale = 10000 if area["unit"] == "m2" else 1
        measurement = "attribute_sum"
    else:
        if (frame.crs is None or geom.isna().any() or geom.is_empty.any() or not geom.is_valid.all()
                or not geom.geom_type.isin(["Polygon", "MultiPolygon"]).all()
                or geom.to_wkb().duplicated().any() or arcgis.get("confirmed_by_arcgis", 0)):
            raise ValueError("La suma geométrica requiere CRS y polígonos válidos, completos y sin duplicados.")
        if check_overlaps and len(geom) > 1 and layer_stats.get("overlapping_pairs") != 0:
            raise ValueError("El control de solapamientos de la capa detectó pares o quedó incompleto.")
        measurements = geom.map(lambda g: area_ha(g, frame.crs))
        values = measurements.map(lambda result: result[0])
        scale = 1
        measurement = measurements.iloc[0][1]
    invalid = ~geom.is_valid
    components = []
    for value in rule["class_values"]:
        mask = selected[field] == value
        components.append({"class_value": value, "area_ha": math.fsum(values[mask]) / scale,
                           "features": int(mask.sum()), "geos_invalid_features": int(invalid[mask].sum())})
    total = math.fsum(c["area_ha"] for c in components)
    if not nonnegative(total):
        raise ValueError("La superficie SIG calculada no es finita.")
    return total, measurement, components


def excel_area(rule):
    from openpyxl import load_workbook

    book = load_workbook(rule["workbook"], read_only=True, data_only=True, keep_links=False)
    try:
        if rule["sheet"] not in book.sheetnames:
            raise ValueError("No existe la hoja de Excel configurada.")
        sheet = book[rule["sheet"]]
        scale = 10000 if rule["excel_unit"] == "m2" else 1
        components = []
        for cell in rule["cells"]:
            value = sheet[cell].value
            if not nonnegative(value):
                raise ValueError(f"{cell} carece de un valor numérico no negativo almacenado o cacheado.")
            components.append({"cell": cell, "area_ha": value / scale})
        return math.fsum(c["area_ha"] for c in components), components
    finally:
        book.close()


def compare(frame, rules, partial, arcgis, layer_stats, check_overlaps, area_ha, issues, issue, source):
    if __package__:
        from . import transition_checks
    else:
        import transition_checks

    results = []
    for rule in rules:
        classes = ", ".join(map(str, rule["class_values"]))
        label = f"{source} [{rule['class_field']}: {classes}] ↔ {rule['workbook']} :: {rule['sheet']}"
        if "cells" in rule:
            label += "!" + ", ".join(rule["cells"])
        detail = {**rule, "workbook": str(rule["workbook"])}
        results.append(detail)
        try:
            gis_ha, method, gis_components = area_total(
                frame, rule, partial, arcgis, layer_stats, check_overlaps, area_ha
            )
            if "transition_accounting" in rule:
                detail.update(gis_ha=gis_ha, measurement=method, gis_components=gis_components,
                              **transition_checks.inspect(rule, gis_ha, nonnegative, issues, issue, label))
                continue
            excel_ha, excel_components = excel_area(rule)
        except (OSError, ValueError, OverflowError) as exc:
            detail.update(status="blocked", reason=str(exc))
            issue(issues, "blocked", "CLASS_AREA_COMPARISON_BLOCKED", label, str(exc))
            continue
        delta = gis_ha - excel_ha
        tolerance = rule.get("absolute_tolerance_ha")
        status = "unclassified" if tolerance is None else (
            "exceeds_tolerance" if abs(delta) > tolerance else "within_tolerance"
        )
        detail.update(status=status, gis_ha=gis_ha, excel_ha=excel_ha, delta_ha=delta,
                      delta_pct_of_excel=None if not excel_ha else 100 * (delta / excel_ha),
                      measurement=method, gis_components=gis_components, excel_components=excel_components,
                      features=sum(c["features"] for c in gis_components),
                      geos_invalid_features=sum(c["geos_invalid_features"] for c in gis_components))
        code = {"unclassified": "CLASS_AREA_DELTA_UNCLASSIFIED",
                "exceeds_tolerance": "CLASS_AREA_DELTA_EXCEEDS_TOLERANCE",
                "within_tolerance": "CLASS_AREA_WITHIN_TOLERANCE"}[status]
        issue(issues, "warning" if status == "exceeds_tolerance" else "info", code, label,
              f"SIG {gis_ha:.6f} ha; Excel {excel_ha:.6f} ha; diferencia {delta:+.6f} ha. "
              f"Método: {method}. Referencia: {rule['source']}.")
    return results

