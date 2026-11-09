#!/usr/bin/env python3
"""GeoQA Precheck v0.1.21: read-only technical diagnostics, never audit determinations."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

VECTOR = {".shp", ".gpkg", ".geojson"}
RASTER = {".tif", ".tiff"}
TABLE = {".csv", ".xlsx", ".xlsm"}
SUPPORTED = VECTOR | RASTER | TABLE


def issue(issues, severity, code, source, detail):
    issues.append({"severity": severity, "code": code, "source": str(source), "detail": str(detail)})


def find_inputs(inputs, output):
    found = {}
    out = output.resolve()
    for raw in inputs:
        path = Path(raw).expanduser().resolve()
        if not path.exists():
            raise FileNotFoundError(f"No existe: {path}")
        candidates = path.rglob("*") if path.is_dir() else [path]
        for p in candidates:
            if p.is_file() and p.suffix.lower() in SUPPORTED and not p.name.startswith("~$"):
                if p == out or out in p.parents:
                    continue
                found[str(p)] = p
    return sorted(found.values(), key=lambda x: str(x).lower())


def file_metadata(path, hash_inputs):
    st = path.stat()
    result = {
        "bytes": st.st_size,
        "modified_utc": datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat(),
    }
    if hash_inputs:
        h = hashlib.sha256()
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                h.update(block)
        result["sha256"] = h.hexdigest()
    return result


def text_table_profile(headers, data, sampled, issues, label):
    names = [str(h).strip() if h is not None else "" for h in headers]
    issues_list = []
    if not names:
        issue(issues, "warning", "EMPTY_TABLE", label, "No hay columnas de datos legibles.")
        return {"rows_checked": 0, "columns": 0, "sampled": sampled}
    duplicates = [x for x, n in Counter(names).items() if x and n > 1]
    if duplicates:
        issue(issues, "warning", "DUPLICATE_COLUMNS", label, f"Cabeceras repetidas: {duplicates[:10]}")
    if any(not name for name in names):
        issue(issues, "warning", "BLANK_COLUMN_NAME", label, "Hay cabeceras vacías.")
    widths = Counter()
    empty = [0] * len(names)
    repeated = 0
    seen = set()
    id_idxs = [i for i, name in enumerate(names) if name.lower() in {"id", "plot_id", "plotid", "feature_id"}]
    ids_seen = {i: set() for i in id_idxs}
    ids_repeated = Counter()
    rows = 0
    for row in data:
        if all(v is None or str(v).strip() == "" for v in row):
            continue
        rows += 1
        widths[len(row)] += 1
        vals = tuple(str(row[i]).strip() if i < len(row) and row[i] is not None else "" for i in range(len(names)))
        for i, v in enumerate(vals):
            if not v:
                empty[i] += 1
        if vals in seen:
            repeated += 1
        else:
            seen.add(vals)
        for i in id_idxs:
            value = vals[i]
            if value:
                if value in ids_seen[i]:
                    ids_repeated[names[i]] += 1
                ids_seen[i].add(value)
    if repeated:
        issue(issues, "warning", "DUPLICATE_ROWS", label, f"{repeated} filas idénticas dentro de la muestra.")
    if ids_repeated:
        issue(issues, "warning", "DUPLICATE_ID", label, f"ID duplicados en la muestra: {dict(ids_repeated)}")
    if len(widths) > 1:
        issue(issues, "warning", "IRREGULAR_ROW_WIDTH", label, f"Columnas por fila variables: {dict(widths)}")
    missing = [{"column": names[i], "missing": n, "pct": round(100 * n / rows, 2)}
               for i, n in enumerate(empty) if n and rows]
    if sampled:
        issue(issues, "info", "SAMPLED_TABLE", label, "Se inspeccionó un máximo de filas; no es un análisis completo.")
    return {
        "rows_checked": rows, "columns": len(names), "sampled": sampled,
        "missing_columns": missing[:100], "duplicate_rows": repeated,
        "duplicate_ids": dict(ids_repeated),
    }


def inspect_csv(path, opts, issues, record):
    with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as fh:
        sample = fh.read(8192)
        fh.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
        rows = csv.reader(fh, dialect)
        headers = next(rows, [])
        data = []
        for _ in range(opts.max_rows + 1):
            try:
                data.append(next(rows))
            except StopIteration:
                break
    sampled = len(data) > opts.max_rows
    if sampled:
        data = data[:opts.max_rows]
    if "\ufffd" in sample:
        issue(issues, "warning", "CSV_ENCODING", path, "Se detectaron caracteres reemplazados al decodificar UTF-8.")
    record["details"] = text_table_profile(headers, data, sampled, issues, path)


def inspect_excel(path, opts, issues, record):
    from openpyxl import load_workbook
    wb = load_workbook(path, read_only=True, data_only=True)
    details = []
    try:
        sheets = wb.worksheets
        for ws in sheets[:opts.max_sheets]:
            it = ws.iter_rows(values_only=True)
            header = next(it, ())
            data = []
            for _ in range(opts.max_rows + 1):
                try:
                    data.append(next(it))
                except StopIteration:
                    break
            sampled = len(data) > opts.max_rows
            if sampled:
                data = data[:opts.max_rows]
            label = f"{path} :: hoja '{ws.title}'"
            nonempty_header = [str(x).strip() for x in header
                               if x is not None and str(x).strip()]
            column_count = max(len(header), ws.max_column or 0)
            coverage = len(nonempty_header) / max(column_count, 1)
            # A worksheet with titles, multiple header rows, or narrative text is
            # NOT a flat table. Do not mislabel structural blank cells as errors.
            tabular = (len(nonempty_header) >= 2 and coverage >= 0.75
                       and len(set(nonempty_header)) == len(nonempty_header)
                       and header and header[0] is not None)
            if tabular:
                stats = text_table_profile(header, data, sampled, issues, label)
                stats["mode"] = "flat_table"
            else:
                populated_cells = sum(
                    1 for row in [header, *data]
                    for cell in row if cell is not None and str(cell).strip()
                )
                stats = {
                    "mode": "complex_worksheet", "rows_checked": len(data),
                    "columns": column_count, "sampled": sampled,
                    "populated_cells_checked": populated_cells,
                    "note": "Diseño complejo: no se validaron encabezados, ID ni filas duplicadas."
                }
                issue(issues, "info", "COMPLEX_WORKSHEET_LAYOUT", label,
                      "Hoja con títulos/encabezados multinivel o estructura no tabular. "
                      "Se omiten controles de cabeceras y duplicados para evitar falsos positivos.")
                if sampled:
                    issue(issues, "info", "SAMPLED_TABLE", label,
                          "Lectura de filas limitada; no es un análisis completo.")
            stats["sheet"] = ws.title
            details.append(stats)
        if len(sheets) > opts.max_sheets:
            issue(issues, "info", "SHEETS_NOT_INSPECTED", path,
                  f"Se inspeccionaron {opts.max_sheets} de {len(sheets)} hojas.")
    finally:
        wb.close()
    record["details"] = {
        "sheets_total": len(sheets), "sheets_checked": len(details),
        "sheets": details, "formula_warning": "Se leen valores cacheados; no se recalculan fórmulas."
    }


def area_ha(geometry, crs):
    from pyproj import CRS, Geod, Transformer
    from shapely.geometry.polygon import orient
    from shapely.ops import transform
    c = CRS.from_user_input(crs)
    if c.is_projected:
        axes = c.axis_info
        factor = axes[0].unit_conversion_factor if axes else None
        if factor is None:
            raise ValueError("Unidad lineal proyectada desconocida.")
        return abs(geometry.area) * factor * factor / 10000, "planimetric"
    if c.is_geographic:
        projection = Transformer.from_crs(c, CRS.from_epsg(4326), always_xy=True)
        wgs84_geom = transform(projection.transform, geometry)
        geod = Geod(ellps="WGS84")
        parts = wgs84_geom.geoms if wgs84_geom.geom_type == "MultiPolygon" else [wgs84_geom]
        area = sum(abs(geod.geometry_area_perimeter(orient(part))[0]) for part in parts)
        return area / 10000, "geodesic_wgs84"
    raise ValueError("CRS no apto para medición superficial.")


def load_area_rules(filename):
    if not filename:
        return []
    p = Path(filename).expanduser().resolve()
    raw = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or not isinstance(raw.get("area_checks"), list):
        raise ValueError("El manifiesto debe contener 'area_checks' (lista).")
    rules = []
    for i, rule in enumerate(raw["area_checks"]):
        if not isinstance(rule, dict) or "path" not in rule or "expected_ha" not in rule:
            raise ValueError(f"Regla de área {i}: faltan path o expected_ha.")
        q = Path(rule["path"])
        if not q.is_absolute():
            q = p.parent / q
        rules.append({
            "path": str(q.resolve()), "layer": rule.get("layer"),
            "expected_ha": float(rule["expected_ha"]),
            "absolute_tolerance_ha": (None if rule.get("absolute_tolerance_ha") is None
                                     else float(rule["absolute_tolerance_ha"])),
            "relative_tolerance_pct": (None if rule.get("relative_tolerance_pct") is None
                                      else float(rule["relative_tolerance_pct"])),
            "source": rule.get("source", "Origen de referencia no especificado")
        })
        for key in ("expected_ha", "absolute_tolerance_ha", "relative_tolerance_pct"):
            value = rules[-1][key]
            if value is not None and (not math.isfinite(value) or value < 0):
                raise ValueError(f"{key} debe ser finito y no negativo.")
    return rules


def compare_area(path, layer, computed_ha, complete, crs_ok, rules, issues, record):
    matches = [r for r in rules if r["path"] == str(path.resolve())
               and (r["layer"] is None or r["layer"] == layer)]
    for rule in matches:
        label = f"{path} :: {layer or 'capa única'}"
        if not complete or not crs_ok or computed_ha is None:
            issue(issues, "blocked", "AREA_COMPARISON_BLOCKED", label,
                  "No se compara área: revise cobertura, geometrías, CRS y control de solapamientos.")
            continue
        expected = rule["expected_ha"]
        delta = computed_ha - expected
        pct = None if expected == 0 else 100 * abs(delta) / abs(expected)
        detail = {
            "source": rule["source"], "calculated_ha": round(computed_ha, 6),
            "reported_ha": expected, "difference_ha": round(delta, 6),
            "difference_pct": None if pct is None else round(pct, 6)
        }
        record.setdefault("comparisons", []).append(detail)
        thresholds = [x for x in [
            rule["absolute_tolerance_ha"],
            (None if rule["relative_tolerance_pct"] is None else
             abs(expected) * rule["relative_tolerance_pct"] / 100)
        ] if x is not None]
        if not thresholds:
            issue(issues, "info", "AREA_DELTA_UNCLASSIFIED", label,
                  f"Diferencia {delta:.6f} ha; sin tolerancia explícita no se declara conformidad.")
        elif abs(delta) > max(thresholds):
            issue(issues, "warning", "AREA_DELTA_EXCEEDS_TOLERANCE", label,
                  f"Diferencia {delta:.6f} ha; umbral declarado {max(thresholds):.6f} ha. Fuente: {rule['source']}")
        else:
            issue(issues, "info", "AREA_WITHIN_DECLARED_TOLERANCE", label,
                  f"Diferencia {delta:.6f} ha dentro del umbral declarado. No es un dictamen normativo.")


def load_arcgis_checks(filename):
    """Read a normalized export of completed ArcGIS Check Geometry runs."""
    if not filename:
        return {}
    manifest = Path(filename).expanduser().resolve()
    raw = json.loads(manifest.read_text(encoding="utf-8-sig"))
    if not isinstance(raw, dict) or raw.get("schema_version") != 1 or not isinstance(raw.get("checks"), list):
        raise ValueError("El manifiesto ArcGIS requiere schema_version=1 y una lista checks.")
    checks = {}
    for check in raw["checks"]:
        path = (manifest.parent / check["path"]).resolve()
        if path.suffix.lower() != ".shp" or path in checks:
            raise ValueError(f"Capa ArcGIS no compatible o repetida: {path}")
        if check["method"] not in {"ESRI", "OGC"} or not check["source"].strip():
            raise ValueError("Cada comprobación requiere método ESRI u OGC y una fuente.")
        hashes = check["sha256"]
        if not isinstance(hashes, dict) or not {".shp", ".shx", ".dbf"} <= hashes.keys():
            raise ValueError("Se requieren huellas de .shp, .shx y .dbf.")
        if any(suffix not in SHAPEFILE_COMPONENTS or len(value) != 64
               or any(c not in "0123456789abcdef" for c in value) for suffix, value in hashes.items()):
            raise ValueError("Las huellas ArcGIS deben ser SHA-256 en minúsculas.")
        problems = check["problems"]
        if not isinstance(problems, list):
            raise ValueError("problems debe ser una lista de resultados de Check Geometry.")
        for problem in problems:
            if (type(problem["fid"]) is not int or problem["fid"] < 0
                    or not problem["problem"].strip()
                    or problem["problem"].strip().casefold() == "could not find spatial index"):
                raise ValueError("Cada defecto requiere un FID y un problema geométrico por entidad.")
        checks[path] = check
    return checks


SHAPEFILE_COMPONENTS = (".shp", ".shx", ".dbf", ".prj", ".cpg")


def shapefile_hashes(path):
    return {suffix: file_metadata(component, True)["sha256"]
            for suffix in SHAPEFILE_COMPONENTS
            if (component := path.with_suffix(suffix)).is_file()}


def classify_geometry(source, invalid_mask, frame, check, evidence_ok, partial, issues):
    count = int(invalid_mask.sum())
    if check is None:
        if count:
            issue(issues, "warning", "GEOS_INVALID_GEOMETRY", source,
                  f"{count} geometrías inválidas según GEOS. Sin contraste ArcGIS.")
        return {"status": "no_evidence"}, False

    arc_fids = {row["fid"] for row in check["problems"]}
    details = {"source": check["source"], "method": check["method"]}
    if not evidence_ok or partial or not arc_fids <= set(frame.index):
        issue(issues, "blocked", "ARCGIS_EVIDENCE_NOT_APPLIED", source,
              "Huellas distintas, lectura parcial o FID de ArcGIS ausente de la capa.")
        if count:
            issue(issues, "warning", "GEOS_INVALID_GEOMETRY", source,
                  f"{count} geometrías inválidas según GEOS. Contraste ArcGIS sin aplicar.")
        return {**details, "status": "not_applied"}, False

    geos_fids = set(frame.index[invalid_mask])
    shared = geos_fids & arc_fids
    geos_only = geos_fids - arc_fids
    if geos_only:
        issue(issues, "warning", "GEOS_INVALID_GEOMETRY", source,
              f"{len(geos_only)} geometrías inválidas según GEOS sin defecto por FID "
              f"en Check Geometry ({check['method']}).")
    if arc_fids:
        issue(issues, "warning", "ARCGIS_CONFIRMED_GEOMETRY_DEFECT", source,
              f"{len(arc_fids)} entidades con defectos en Check Geometry ({check['method']}); "
              f"{len(shared)} también marcadas por GEOS. Fuente: {check['source']}.")
    return {**details, "status": "matched", "geos_only": len(geos_only),
            "confirmed_by_arcgis": len(arc_fids), "shared": len(shared),
            "arcgis_only": len(arc_fids - geos_fids),
            "problems": check["problems"]}, bool(arc_fids)


def inspect_vector(path, opts, issues, record, rules, arcgis_check, class_rules=()):
    if __package__:
        from . import class_area_checks
    else:
        import class_area_checks
    import geopandas as gpd
    import fiona
    layers = fiona.listlayers(path) if path.suffix.lower() == ".gpkg" else [None]
    summaries = []
    for rule in class_rules:
        if rule.get("layer") not in layers:
            issue(issues, "blocked", "CLASS_AREA_COMPARISON_BLOCKED", path,
                  f"No existe la capa configurada: {rule.get('layer')}.")
    evidence_ok = arcgis_check is not None and shapefile_hashes(path) == arcgis_check["sha256"]
    for layer in layers:
        source = f"{path} :: {layer}" if layer else str(path)
        kw = {"layer": layer} if layer else {}
        if evidence_ok:
            # Pyogrio exposes the physical shapefile FID, including gaps from deleted rows.
            import pyogrio
            frame = pyogrio.read_dataframe(path, max_features=opts.max_features + 1, fid_as_index=True, **kw)
            evidence_ok = shapefile_hashes(path) == arcgis_check["sha256"]
        else:
            frame = gpd.read_file(path, rows=opts.max_features + 1, **kw)
        partial = len(frame) > opts.max_features
        if partial:
            frame = frame.iloc[:opts.max_features].copy()
            issue(issues, "blocked", "VECTOR_PARTIAL_READ", source,
                  f"Solo se analizaron {opts.max_features} entidades; el área parcial no representa el total.")
        if frame.crs is None:
            issue(issues, "blocked", "MISSING_CRS", source, "No se ha definido un CRS en la capa.")
        elif frame.crs.to_epsg() == 3857:
            issue(issues, "warning", "WEB_MERCATOR_AREA", source,
                  "EPSG:3857 distorsiona superficies; no usar estas áreas como evidencia oficial sin evaluación.")
        geometries = frame.geometry
        nulls = int(geometries.isna().sum())
        empty = int(geometries.is_empty.sum())
        valid = geometries.is_valid.fillna(False)
        invalid_mask = ~valid & ~geometries.isna() & ~geometries.is_empty
        invalid = int(invalid_mask.sum())
        if nulls or empty:
            issue(issues, "warning", "EMPTY_GEOMETRY", source, f"Nulas: {nulls}, vacías: {empty}.")
        arcgis, arcgis_defect = classify_geometry(
            source, invalid_mask, frame, arcgis_check, evidence_ok, partial, issues
        )
        distinct = set()
        dupes = 0
        for geom in geometries:
            if geom is None or geom.is_empty:
                continue
            binary = geom.wkb
            if binary in distinct:
                dupes += 1
            distinct.add(binary)
        if dupes:
            issue(issues, "warning", "DUPLICATE_GEOMETRY", source,
                  f"{dupes} geometrías duplicadas (WKB idéntico) en la muestra.")
        polygon_geoms = [g for g in geometries if g is not None and not g.is_empty
                         and g.is_valid and g.geom_type in ("Polygon", "MultiPolygon")]
        total = None
        calculation = None
        if frame.crs and polygon_geoms:
            total = 0.0
            for geom in polygon_geoms:
                a, calculation = area_ha(geom, frame.crs)
                total += a
        non_polygon = sum(
            1 for g in geometries if g is not None and not g.is_empty
            and g.geom_type not in ("Polygon", "MultiPolygon")
        )
        complete = (not partial and invalid == 0 and nulls == 0 and empty == 0
                    and dupes == 0 and non_polygon == 0 and bool(polygon_geoms) and not arcgis_defect)
        summaries.append({
            "layer": layer, "features_checked": len(frame), "read_partial": partial,
            "crs": None if frame.crs is None else str(frame.crs),
            "geometry_types": dict(Counter(geometries.geom_type.dropna())),
            "null_geometries": nulls, "empty_geometries": empty,
            "invalid_geometries": invalid, "arcgis_geometry_check": arcgis,
            "duplicate_geometries": dupes,
            "non_polygon_geometries": non_polygon,
            "valid_polygon_area_ha": None if total is None else round(total, 6),
            "area_method": calculation,
        })
        overlap_ok = True
        if opts.check_overlaps and len(polygon_geoms) > 1:
            overlap_ok = False
            if partial or len(frame) > opts.overlap_limit:
                issue(issues, "blocked", "OVERLAP_NOT_RUN", source,
                      "Comprobación de solapamientos omitida por límite de tamaño o lectura parcial.")
            elif frame.crs is None:
                issue(issues, "blocked", "OVERLAP_NOT_RUN", source, "CRS ausente.")
            else:
                polys = frame[frame.geometry.geom_type.isin(["Polygon", "MultiPolygon"])
                              & frame.geometry.is_valid].copy()
                pairs = 0
                try:
                    index = polys.sindex
                    for idx, geom in enumerate(polys.geometry):
                        candidates = index.query(geom, predicate="intersects")
                        for other in candidates:
                            if int(other) <= idx:
                                continue
                            inter = geom.intersection(polys.geometry.iloc[int(other)])
                            if not inter.is_empty and inter.area > 1e-10:
                                pairs += 1
                    overlap_ok = pairs == 0
                    summaries[-1]["overlapping_pairs"] = pairs
                    if pairs:
                        issue(issues, "warning", "OVERLAPPING_POLYGONS", source,
                              f"{pairs} pares con intersección de área positiva. Verificar si se espera exclusividad.")
                except Exception as exc:
                    issue(issues, "blocked", "OVERLAP_NOT_RUN", source, f"Fallo en el índice espacial: {exc}")
        complete = complete and overlap_ok
        summaries[-1]["area_complete_for_comparison"] = complete and frame.crs is not None
        compare_area(path, layer, total, complete, frame.crs is not None, rules, issues, record)
        layer_rules = [rule for rule in class_rules if rule.get("layer") == layer]
        if layer_rules:
            summaries[-1]["class_area_comparisons"] = class_area_checks.compare(
                frame, layer_rules, partial, arcgis, summaries[-1], opts.check_overlaps,
                area_ha, issues, issue, source
            )
    record["details"] = {"layers": summaries, "layers_checked": len(summaries)}


def inspect_raster(path, opts, issues, record):
    import rasterio
    with rasterio.open(path) as ds:
        crs = None if ds.crs is None else str(ds.crs)
        details = {
            "crs": crs, "width": ds.width, "height": ds.height,
            "bands": ds.count, "pixel_size": list(ds.res),
            "nodata": ds.nodata, "bounds": list(ds.bounds),
            "dtypes": list(ds.dtypes), "driver": ds.driver,
            "overview_levels_band1": ds.overviews(1) if ds.count else [],
            "sampled_pixels": False, "note": "Inspección de metadatos; no se validan clases ni exactitud temática."
        }
        if ds.crs is None:
            issue(issues, "blocked", "MISSING_RASTER_CRS", path, "Raster sin sistema de referencia.")
        if ds.nodata is None:
            issue(issues, "info", "UNSPECIFIED_NODATA", path, "NoData no definido; verificar significado.")
        if ds.width <= 0 or ds.height <= 0:
            issue(issues, "warning", "INVALID_GRID", path, "Dimensiones de raster no válidas.")
        record["details"] = details


def render_markdown(report):
    lines = [
        "# GeoQA Precheck — informe técnico", "",
        f"**Fecha UTC:** {report['run_utc']}",
        f"**Estado:** {report['status']}",
        f"**Archivos inspeccionados:** {report['summary']['files_checked']}",
        f"**Incidencias técnicas:** {report['summary']['issues_total']}", "",
        "> Este informe NO establece conformidad VCS/CCB/ART ni propone CAR/CLAR.",
        "> Las advertencias son indicios a investigar, no hallazgos formales.", "",
        "## Inventario", "",
        "| Archivo | Tipo | Estado |", "|---|---|---|"
    ]
    for f in report["files"]:
        name = f["path"].replace("|", "\\|")
        lines.append(f"| {name} | {f['type']} | {f['status']} |")
    lines += ["", "## Diagnósticos", ""]
    if not report["issues"]:
        lines.append("No se identificaron incidencias con los controles ejecutados.")
    for item in report["issues"]:
        lines.append(f"- **{item['severity'].upper()} · {item['code']}** — "
                     f"{item['source']}: {item['detail']}")
    lines += ["", "## Limitaciones y condiciones de uso", "",
              "- Las tablas pueden estar muestreadas; revisar 'SAMPLED_TABLE'.",
              "- Los libros Excel se leen mediante valores cacheados; no se recalculan fórmulas.",
              "- Las áreas dependen de la definición geométrica, CRS y método de medición.",
              "- El total de áreas de polígonos superpuestos puede contar superficies más de una vez.",
              "- No se sustituye la revisión normativa y documental de afolu-audit-reviewer.",
              "- No se ha modificado ningún archivo de entrada.", ""]
    return "\n".join(lines)


def run(opts):
    try:
        from . import annual_rate_checks, class_area_checks, formula_checks, parameter_checks, soc_checks, workbook_comparisons
        from . import column_mapping_checks
        from . import workbook_structure_checks
        from . import monitoring_period_checks
        from . import reported_reduction_checks
        from . import conservation_checks
    except ImportError:
        import annual_rate_checks
        import class_area_checks
        import column_mapping_checks
        import formula_checks
        import parameter_checks
        import soc_checks
        import workbook_comparisons
        import workbook_structure_checks
        import monitoring_period_checks
        import reported_reduction_checks
        import conservation_checks

    if opts.max_features < 1 or opts.max_rows < 1 or opts.max_sheets < 1 or opts.overlap_limit < 1:
        raise ValueError("Todos los límites de inspección deben ser >= 1.")
    output = Path(opts.out).expanduser().resolve()
    # Isolate generated files from source folders, including shapefile sidecars.
    for raw in opts.paths:
        source = Path(raw).expanduser().resolve()
        source_root = source if source.is_dir() else source.parent
        if output == source_root or source_root in output.parents:
            raise ValueError("--out debe estar fuera de los directorios que contienen archivos de entrada.")
    inputs = find_inputs(opts.paths, output)
    if not inputs:
        raise ValueError("No se encontraron ficheros compatibles en las rutas indicadas.")
    if output.exists():
        raise FileExistsError("--out debe ser una carpeta nueva.")
    rules = load_area_rules(opts.manifest)
    arcgis_manifest = getattr(opts, 'arcgis_evidence', None)
    arcgis_checks = load_arcgis_checks(arcgis_manifest)
    formula_manifest = getattr(opts, "formula_checks", None)
    formula_rules = formula_checks.load_rules(formula_manifest)
    class_manifest = getattr(opts, "class_area_checks", None)
    class_rules = class_area_checks.load_rules(class_manifest)
    annual_manifest = getattr(opts, "annual_rate_checks", None)
    annual_rules = annual_rate_checks.load_rules(annual_manifest)
    parameter_manifest = getattr(opts, "parameter_checks", None)
    parameter_rules = parameter_checks.load_rules(parameter_manifest)
    soc_manifest = getattr(opts, "soc_checks", None)
    soc_rules = soc_checks.load_rules(soc_manifest)
    workbook_manifest = getattr(opts, "workbook_comparisons", None)
    workbook_rules = workbook_comparisons.load_rules(workbook_manifest)
    mapping_manifest = getattr(opts, "column_mapping_checks", None)
    mapping_rules = column_mapping_checks.load_rules(mapping_manifest)
    structure_manifest = getattr(opts, "workbook_structure_checks", None)
    structure_rules = workbook_structure_checks.load_rules(structure_manifest)
    monitoring_manifest = getattr(opts, "monitoring_period_checks", None)
    monitoring_rules = monitoring_period_checks.load_rules(monitoring_manifest)
    reduction_manifest = getattr(opts, "reported_reduction_checks", None)
    reduction_rules = reported_reduction_checks.load_rules(reduction_manifest)
    conservation_manifest = getattr(opts, "conservation_checks", None)
    conservation_rules = conservation_checks.load_rules(conservation_manifest)
    issues = []
    files = []
    input_paths = {p.resolve() for p in inputs}
    for unmatched in sorted(monitoring_rules.keys() - input_paths):
        issue(issues, "blocked", "MONITORING_PERIOD_CHECK_NOT_RUN", unmatched,
              "El libro configurado no se encuentra entre las entradas.")
    for unmatched in sorted(structure_rules.keys() - input_paths):
        issue(issues, "blocked", "WORKBOOK_STRUCTURE_CHECK_NOT_RUN", unmatched,
              "El libro configurado no se encuentra entre las entradas.")
    for unmatched in sorted(mapping_rules.keys() - input_paths):
        issue(issues, "blocked", "COLUMN_MAPPING_NOT_RUN", unmatched,
              "El libro configurado no se encuentra entre las entradas.")
    for unmatched in sorted(soc_rules.keys() - input_paths):
        issue(issues, "blocked", "SOC_CHECK_NOT_RUN", unmatched,
              "El libro configurado no se encuentra entre las entradas.")
    for unmatched in sorted(parameter_rules.keys() - input_paths):
        issue(issues, "blocked", "PARAMETER_VALUE_UNAVAILABLE", unmatched,
              "El libro configurado no se encuentra entre las entradas.")
    for unmatched in sorted(annual_rules.keys() - input_paths):
        issue(issues, "blocked", "ANNUAL_RATE_CHECK_NOT_RUN", unmatched,
              "El libro configurado no se encuentra entre las entradas.")
    for vector, comparisons in class_rules.items():
        for rule in comparisons:
            if vector not in input_paths or rule["workbook"] not in input_paths:
                issue(issues, "blocked", "CLASS_AREA_COMPARISON_BLOCKED", vector,
                      f"El vector y el libro deben figurar entre las entradas: {rule['workbook']}.")
    for unmatched in sorted(formula_rules.keys() - {p.resolve() for p in inputs}):
        issue(issues, "blocked", "FORMULA_CHECK_NOT_RUN", unmatched,
              "El libro configurado no se encuentra entre las entradas.")
    for unmatched in sorted(arcgis_checks.keys() - {p.resolve() for p in inputs}):
        issue(issues, "blocked", "ARCGIS_EVIDENCE_NOT_APPLIED", unmatched,
              "La capa del manifiesto ArcGIS no se encuentra entre las entradas.")
    for p in inputs:
        r = {"path": str(p), "type": p.suffix.lower(), "status": "ok"}
        try:
            r["source_metadata"] = file_metadata(p, opts.hash_inputs)
            if p.suffix.lower() in VECTOR:
                comparisons = [rule for rule in class_rules.get(p.resolve(), [])
                               if rule["workbook"] in input_paths]
                inspect_vector(p, opts, issues, r, rules, arcgis_checks.get(p.resolve()), comparisons)
            elif p.suffix.lower() in RASTER:
                inspect_raster(p, opts, issues, r)
            elif p.suffix.lower() == ".csv":
                inspect_csv(p, opts, issues, r)
            else:
                inspect_excel(p, opts, issues, r)
                if p.resolve() in formula_rules:
                    r["details"]["formula_checks"] = formula_checks.inspect(
                        p, formula_rules[p.resolve()], issues, issue
                    )
                if p.resolve() in annual_rules:
                    r["details"]["annual_rate_checks"] = annual_rate_checks.inspect(
                        p, annual_rules[p.resolve()], issues, issue
                    )
                if p.resolve() in parameter_rules:
                    r["details"]["parameter_checks"] = parameter_checks.inspect(
                        p, parameter_rules[p.resolve()], issues, issue
                    )
                if p.resolve() in soc_rules:
                    r["details"]["soc_checks"] = soc_checks.inspect(p, soc_rules[p.resolve()], issues, issue)
                if p.resolve() in mapping_rules:
                    r["details"]["column_mapping_checks"] = column_mapping_checks.inspect(
                        p, mapping_rules[p.resolve()], issues, issue
                    )
                if p.resolve() in structure_rules:
                    r["details"]["workbook_structure_checks"] = workbook_structure_checks.inspect(
                        p, structure_rules[p.resolve()], issues, issue
                    )
                if p.resolve() in monitoring_rules:
                    r["details"]["monitoring_period_checks"] = monitoring_period_checks.inspect(
                        p, monitoring_rules[p.resolve()], issues, issue
                    )
        except Exception as exc:
            r["status"] = "could_not_inspect"
            issue(issues, "blocked", "FILE_NOT_INSPECTED", p, f"{type(exc).__name__}: {exc}")
        files.append(r)
    comparisons = workbook_comparisons.compare(workbook_rules, input_paths, file_metadata, issues, issue)
    reductions = reported_reduction_checks.compare(reduction_rules, input_paths, issues, issue)
    conservation = conservation_checks.compare(conservation_rules, input_paths, opts.max_features, issues, issue)
    failed = sum(f["status"] != "ok" for f in files)
    report = {
        "tool": "geoqa-precheck", "version": "0.1.21",
        "run_utc": datetime.now(timezone.utc).isoformat(),
        "status": ("partial" if failed else
                   "completed_with_observations" if issues else "completed"),
        "limitations": [
            "Diagnóstico técnico, no dictamen de auditoría.",
            "No se recalculan fórmulas de Excel.",
            "Las lecturas parciales no sirven para reconciliar totales."
        ],
        "parameters": {
            "max_features": opts.max_features, "max_rows": opts.max_rows,
            "max_sheets": opts.max_sheets, "check_overlaps": opts.check_overlaps,
            "hash_inputs": opts.hash_inputs, "arcgis_evidence": arcgis_manifest,
            "formula_checks": formula_manifest, "class_area_checks": class_manifest,
            "annual_rate_checks": annual_manifest, "parameter_checks": parameter_manifest,
            "soc_checks": soc_manifest, "workbook_comparisons": workbook_manifest,
            "column_mapping_checks": mapping_manifest, "workbook_structure_checks": structure_manifest,
            "monitoring_period_checks": monitoring_manifest, "reported_reduction_checks": reduction_manifest,
            "conservation_checks": conservation_manifest
        },
        "files": files, "issues": issues,
        "summary": {
            "files_checked": len(files), "files_not_inspected": failed,
            "issues_total": len(issues),
            "by_severity": dict(Counter(i["severity"] for i in issues))
        },
    }
    if workbook_manifest:
        report["workbook_comparisons"] = comparisons
    if reduction_manifest:
        report["reported_reduction_checks"] = reductions
    if conservation_manifest:
        report["conservation_checks"] = conservation
    output.mkdir(parents=True, exist_ok=False)
    (output / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    (output / "report.md").write_text(render_markdown(report), encoding="utf-8")
    with (output / "issues.csv").open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=["severity", "code", "source", "detail"])
        writer.writeheader()
        writer.writerows(issues)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description="GeoQA: diagnóstico SIG/tabular de solo lectura.")
    parser.add_argument("paths", nargs="+", help="Archivos o directorios de entrada.")
    parser.add_argument("--out", required=True, help="Carpeta de resultados (separada de datos fuente).")
    parser.add_argument("--arcgis-evidence", help="Manifiesto JSON de resultados Check Geometry para shapefiles.")
    parser.add_argument("--formula-checks", help="Manifiesto JSON de controles de fórmulas por hoja y rango.")
    parser.add_argument("--class-area-checks", help="Manifiesto JSON de conciliación de clases SIG con celdas Excel.")
    parser.add_argument("--annual-rate-checks", help="Manifiesto JSON de tasas anuales e inventario cartográfico.")
    parser.add_argument("--parameter-checks", help="Manifiesto JSON de parámetros documentados y usos en Excel.")
    parser.add_argument("--soc-checks", help="Manifiesto JSON de contabilización del carbono orgánico del suelo.")
    parser.add_argument("--workbook-comparisons", help="Manifiesto JSON de pares de libros Excel para cotejo por celda.")
    parser.add_argument("--column-mapping-checks", help="Manifiesto JSON de cotejo directo y cruzado de columnas.")
    parser.add_argument("--workbook-structure-checks", help="Manifiesto JSON de vínculos e instrucciones de libros Excel.")
    parser.add_argument("--monitoring-period-checks", help="Manifiesto JSON de fechas, bloques y prorrateo inicial.")
    parser.add_argument("--reported-reduction-checks", help="Manifiesto JSON de cifras de reducción del PDF y celdas Excel.")
    parser.add_argument("--conservation-checks", help="Manifiesto JSON de conservación declarada y cobertura de monitoreo.")
    parser.add_argument("--manifest", help="JSON opcional con referencias y tolerancias de área.")
    parser.add_argument("--max-features", type=int, default=20000)
    parser.add_argument("--max-rows", type=int, default=3000)
    parser.add_argument("--max-sheets", type=int, default=12)
    parser.add_argument("--check-overlaps", action="store_true",
                        help="Costoso; verificar si las capas deben ser espacialmente exclusivas.")
    parser.add_argument("--overlap-limit", type=int, default=2000)
    parser.add_argument("--hash-inputs", action="store_true")
    args = parser.parse_args(argv)
    try:
        report = run(args)
        print(json.dumps({"status": report["status"], "output": str(Path(args.out).resolve()),
                          "summary": report["summary"]}, ensure_ascii=False))
        return 0 if report["summary"]["files_not_inspected"] == 0 else 2
    except Exception as exc:
        print(f"ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
