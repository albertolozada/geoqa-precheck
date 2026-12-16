"""Capa de interpretación: de hallazgos a propuestas de corrección no destructivas.

Cada hallazgo de ``spatial_checks`` pasa por una regla explícita que decide
una de tres salidas:

- ``automatica``: la corrección es inequívoca y se puede aplicar en una copia
  (por ejemplo, coordenadas invertidas que con el orden correcto caen dentro del
  área, o una geometría inválida que ``make_valid`` repara sin cambiar el área);
- ``revision``: hay una corrección posible pero depende de un criterio que debe
  decidir una persona (qué estrato se queda un solape, qué parcela duplicada es
  la buena);
- ``informativa``: no hay nada que corregir en los datos, pero conviene saberlo.

Las propuestas se registran en un log con el valor anterior y el propuesto. Con
``apply`` se escriben copias corregidas en la carpeta de salida aplicando solo
las automáticas; los archivos de entrada nunca se modifican.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import geopandas as gpd
import shapely

AUTO, REVIEW, INFO = "automatica", "revision", "informativa"
MAX_AREA_CHANGE_PCT = 0.1  # make_valid se acepta sin revisión solo si el área cambia menos


@dataclass
class Proposal:
    finding: object
    decision: str            # automatica | revision | informativa
    action: str              # qué se propone hacer
    rationale: str           # por qué se decide así
    before: str = ""
    after: str = ""
    new_geometry: object = None   # para correcciones geométricas automáticas
    drop: bool = False            # para duplicados exactos
    applied: bool = False
    extra: dict = field(default_factory=dict)


def _wkt(geom, digits=6):
    return "" if geom is None else shapely.to_wkt(geom, rounding_precision=digits)


def decide(finding, ctx) -> Proposal:
    code = finding.code
    lyr = ctx.layers.get(finding.layer)
    frame = lyr.frame if lyr else None
    if code == "SWAPPED_COORDINATES":
        fid = finding.fids[0]
        geom = frame.geometry.loc[fid]
        lon, lat = finding.values["swapped_lonlat"]
        new = gpd.GeoSeries([shapely.Point(lon, lat)], crs=4326).to_crs(frame.crs).iloc[0]
        return Proposal(finding, AUTO, "Intercambiar longitud y latitud",
                        "Con el orden corregido el punto cae dentro del área; el error de tecleo es la única "
                        "explicación compatible con los dos órdenes.",
                        before=_wkt(geom), after=_wkt(new), new_geometry=new)
    if code == "INVALID_GEOMETRY":
        fid = finding.fids[0]
        geom = frame.geometry.loc[fid]
        fixed = shapely.make_valid(geom)
        if frame.crs is not None and ctx.area_crs is not None:
            s = gpd.GeoSeries([geom.buffer(0) if not geom.is_valid else geom, fixed], crs=frame.crs).to_crs(ctx.area_crs)
            a0, a1 = float(shapely.area(shapely.make_valid(s.iloc[0]))), float(shapely.area(s.iloc[1]))
        else:
            a0, a1 = float(geom.area), float(fixed.area)
        change = 0.0 if a0 == 0 else 100 * abs(a1 - a0) / a0
        same_type = fixed.geom_type.replace("Multi", "") == geom.geom_type.replace("Multi", "")
        if same_type and change < MAX_AREA_CHANGE_PCT:
            return Proposal(finding, AUTO, "Reparar con make_valid en una copia",
                            f"La reparación conserva el tipo de geometría y cambia el área un {change:.3f} %.",
                            before=_wkt(geom), after=_wkt(fixed), new_geometry=fixed,
                            extra={"area_change_pct": round(change, 4)})
        return Proposal(finding, REVIEW, "Revisar la digitalización antes de reparar",
                        f"make_valid cambiaría el tipo de geometría ({geom.geom_type} a {fixed.geom_type}) "
                        f"o el área un {change:.2f} %: la reparación automática podría alterar el área auditada.",
                        before=_wkt(geom), after=_wkt(fixed), extra={"area_change_pct": round(change, 4)})
    if code == "DUPLICATE_GEOMETRY":
        if finding.values.get("same_attributes"):
            return Proposal(finding, AUTO, "Conservar la primera entidad y retirar las copias exactas",
                            "Geometría y atributos idénticos: las copias no aportan información.",
                            before=f"FID {finding.fids}", after=f"FID {finding.fids[:1]}", drop=True)
        return Proposal(finding, REVIEW, "Decidir qué registro es el correcto",
                        "Misma geometría con atributos distintos (por ejemplo dos parcelas en el mismo punto): "
                        "puede faltar una coordenada o sobrar un registro.",
                        before=f"FID {finding.fids}")
    if code == "OVERLAPPING_POLYGONS":
        return Proposal(finding, REVIEW, "Asignar la superficie solapada a un solo polígono",
                        "Qué polígono se queda el solape depende del criterio de estratificación del proyecto; "
                        "mientras tanto la suma de superficies cuenta el solape dos veces.",
                        extra={"overlap_ha": finding.values.get("overlap_ha")})
    if code == "POINT_ON_BOUNDARY":
        return Proposal(finding, REVIEW, "Confirmar a qué polígono pertenece el punto",
                        "Sobre el límite la pertenencia depende de la precisión del GPS y de la digitalización.")
    if code == "POINT_OUTSIDE_AREA":
        return Proposal(finding, REVIEW, "Verificar la coordenada o la validez de la parcela",
                        "Ninguna corrección simple (ni el orden de las coordenadas) la lleva dentro del área.")
    if code == "WRONG_STRATUM":
        v = finding.values
        return Proposal(finding, REVIEW, f"Revisar el estrato declarado ('{v['declared']}' frente a '{v['mapped']}')",
                        "Puede estar mal el atributo de la parcela o el límite del estrato; los datos solos no lo dicen.",
                        before=v["declared"], after=v["mapped"])
    if code == "MISSING_CRS":
        b = finding.values.get("bounds", [])
        hint = ("Las coordenadas están en rango de grados: EPSG:4326 es probable, pero no seguro."
                if b and all(abs(x) <= 180 for x in b) else "Hay que pedir el CRS a quien entregó la capa.")
        return Proposal(finding, REVIEW, "Definir el CRS con la documentación de la entrega", hint)
    if code == "OVERLAP_WITH_OTHER_LAYER":
        return Proposal(finding, REVIEW, "Contrastar el solape con las reglas del programa y la documentación",
                        "Un solape con un área protegida u otro proyecto puede estar permitido o excluido según el caso.",
                        extra={"overlap_ha": finding.values.get("overlap_ha")})
    if code == "EMPTY_GEOMETRY":
        return Proposal(finding, REVIEW, "Recuperar la geometría o retirar el registro",
                        "Un registro sin geometría puede ser un error de exportación o un dato pendiente.")
    return Proposal(finding, INFO, "Ninguna", "Información útil para la revisión; no requiere corrección.")


def interpret(findings, ctx) -> list:
    return [decide(f, ctx) for f in findings]


def apply_automatic(proposals, ctx, out_dir) -> dict:
    """Escribe copias corregidas (solo propuestas automáticas). Devuelve rutas por capa."""
    written = {}
    by_layer = {}
    for p in proposals:
        if p.decision == AUTO:
            by_layer.setdefault(p.finding.layer, []).append(p)
    for name, props in by_layer.items():
        frame = ctx.layers[name].frame.copy()
        drop = []
        for p in props:
            if p.new_geometry is not None:
                frame.loc[p.finding.fids[0], frame.geometry.name] = p.new_geometry
            if p.drop:
                drop.extend(p.finding.fids[1:])
            p.applied = True
        frame = frame.drop(index=drop)
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"{name}_corregida.gpkg"
        frame.to_file(path, layer=name, driver="GPKG")
        written[name] = str(path)
    return written
