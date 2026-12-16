"""Comprobaciones espaciales deterministas, vectorizadas sobre la capa completa.

Todas siguen la misma interfaz: una función que recibe el contexto (capas ya
leídas y CRS métricos) y devuelve una lista de ``Finding``. Ninguna modifica
las capas; la reparación de geometrías solo se propone (ver ``qa_agent``).

Las operaciones usan las funciones vectorizadas de Shapely 2 (validez, motivos,
predicados, distancias, áreas) sobre arrays de geometrías, sin bucles por
entidad salvo para redactar el detalle de cada hallazgo.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

import geopandas as gpd
import numpy as np
import shapely
from pyproj import CRS

SEVERITIES = ("blocked", "warning", "info")


@dataclass
class Finding:
    check: str               # identificador de la comprobación
    code: str                # código estable del hallazgo
    severity: str            # blocked | warning | info
    layer: str               # capa afectada
    fids: list               # índices de las entidades afectadas (vacío si es de capa)
    detail: str              # descripción en español, con cifras
    location: object = None  # geometría donde se ubica el problema, en el CRS de la capa
    values: dict = field(default_factory=dict)  # cifras para el agente y el informe


@dataclass
class Layer:
    name: str
    frame: gpd.GeoDataFrame
    role: str                # area | strata | points | other


@dataclass
class Context:
    layers: dict             # nombre -> Layer
    metric_crs: CRS | None   # UTM local para distancias
    area_crs: CRS | None     # Lambert azimutal de igual área local para superficies
    stratum_field: str | None = None
    point_stratum_field: str | None = None
    edge_m: float = 30.0
    boundary_tol_m: float = 0.5
    min_overlap_ha: float = 0.0001

    def by_role(self, role):
        return [lyr for lyr in self.layers.values() if lyr.role == role]


Check = Callable[[Context], list]
REGISTRY: dict[str, Check] = {}


def check(name: str):
    def deco(fn):
        REGISTRY[name] = fn
        fn.check_name = name
        return fn
    return deco


def local_crs(frames) -> tuple[CRS | None, CRS | None]:
    """CRS métricos locales: UTM para distancias y LAEA centrada para áreas."""
    usable = [f for f in frames if f.crs is not None and len(f) and not f.geometry.isna().all()]
    if not usable:
        return None, None
    wgs = [f.to_crs(4326) for f in usable]
    bounds = np.array([f.total_bounds for f in wgs])
    minx, miny = np.nanmin(bounds[:, 0]), np.nanmin(bounds[:, 1])
    maxx, maxy = np.nanmax(bounds[:, 2]), np.nanmax(bounds[:, 3])
    if not (-180 <= minx <= 180 and -90 <= miny <= 90 and -180 <= maxx <= 180 and -90 <= maxy <= 90):
        return None, None
    lon, lat = (minx + maxx) / 2, (miny + maxy) / 2
    metric = wgs[0].estimate_utm_crs()
    area = CRS.from_proj4(f"+proj=laea +lat_0={lat:.6f} +lon_0={lon:.6f} +datum=WGS84 +units=m +no_defs")
    return metric, area


def _geoms(frame, crs=None):
    g = frame.geometry if crs is None or frame.crs is None else frame.geometry.to_crs(crs)
    return np.asarray(g.values, dtype=object)


def _present(arr):
    return ~(shapely.is_missing(arr) | shapely.is_empty(arr))


# --- Comprobaciones de capa -------------------------------------------------

@check("crs")
def crs_check(ctx: Context):
    out = []
    for lyr in ctx.layers.values():
        crs = lyr.frame.crs
        if crs is None:
            out.append(Finding("crs", "MISSING_CRS", "blocked", lyr.name, [],
                               "La capa no tiene CRS definido; no se mide nada sobre ella.",
                               values={"bounds": [float(x) for x in lyr.frame.total_bounds]}))
        elif crs.to_epsg() == 3857:
            out.append(Finding("crs", "WEB_MERCATOR", "warning", lyr.name, [],
                               "EPSG:3857 distorsiona superficies y distancias; las mediciones usan un CRS local."))
        elif crs.is_geographic:
            out.append(Finding("crs", "GEOGRAPHIC_CRS", "info", lyr.name, [],
                               f"Capa en grados ({crs.to_string()}); se mide en CRS métricos locales."))
    return out


@check("empty_geometry")
def empty_geometry(ctx: Context):
    out = []
    for lyr in ctx.layers.values():
        arr = _geoms(lyr.frame)
        bad = np.flatnonzero(~_present(arr))
        if bad.size:
            out.append(Finding("empty_geometry", "EMPTY_GEOMETRY", "warning", lyr.name,
                               lyr.frame.index[bad].tolist(),
                               f"{bad.size} entidades sin geometría o con geometría vacía."))
    return out


@check("invalid_geometry")
def invalid_geometry(ctx: Context):
    out = []
    for lyr in ctx.layers.values():
        arr = _geoms(lyr.frame)
        present = _present(arr)
        invalid = present & ~shapely.is_valid(arr)
        reasons = shapely.is_valid_reason(arr[invalid])
        for i, reason in zip(np.flatnonzero(invalid), reasons):
            fid = lyr.frame.index[i]
            loc = shapely.point_on_surface(arr[i])
            out.append(Finding("invalid_geometry", "INVALID_GEOMETRY", "warning", lyr.name, [fid],
                               f"Geometría inválida según GEOS: {reason}.", location=loc,
                               values={"reason": reason}))
    return out


@check("duplicate_geometry")
def duplicate_geometry(ctx: Context):
    out = []
    for lyr in ctx.layers.values():
        arr = _geoms(lyr.frame)
        present = _present(arr)
        keys = np.full(len(arr), None, dtype=object)
        keys[present] = shapely.to_wkb(shapely.normalize(arr[present]), hex=True)
        groups = {}
        for i, k in enumerate(keys):
            if k is not None:
                groups.setdefault(k, []).append(i)
        for idx in groups.values():
            if len(idx) > 1:
                fids = lyr.frame.index[idx].tolist()
                attrs = lyr.frame.drop(columns=lyr.frame.geometry.name).iloc[idx]
                same_attrs = bool((attrs.nunique(dropna=False) <= 1).all())
                out.append(Finding("duplicate_geometry", "DUPLICATE_GEOMETRY", "warning", lyr.name, fids,
                                   f"{len(idx)} entidades con geometría idéntica"
                                   f"{' y mismos atributos' if same_attrs else ' y atributos distintos'}.",
                                   location=shapely.point_on_surface(arr[idx[0]]),
                                   values={"same_attributes": same_attrs}))
    return out


@check("overlap")
def overlap(ctx: Context):
    """Solapes de área positiva dentro de cada capa de polígonos (estratos, área)."""
    out = []
    if ctx.area_crs is None:
        return out
    for lyr in ctx.by_role("strata") + ctx.by_role("area"):
        frame = lyr.frame
        arr = _geoms(frame, ctx.area_crs)
        ok = _present(arr) & shapely.is_valid(arr) & np.isin(shapely.get_type_id(arr), [3, 6])
        idx = np.flatnonzero(ok)
        if idx.size < 2:
            continue
        tree = shapely.STRtree(arr[idx])
        left, right = tree.query(arr[idx], predicate="intersects")
        keep = left < right
        left, right = idx[left[keep]], idx[right[keep]]
        if not left.size:
            continue
        inter = shapely.intersection(arr[left], arr[right])
        ha = shapely.area(inter) / 10_000
        for a, b, g, h in zip(left, right, inter, ha):
            if h <= ctx.min_overlap_ha:
                continue
            fa, fb = frame.index[a], frame.index[b]
            label = ""
            if ctx.stratum_field and ctx.stratum_field in frame:
                label = f" ({frame.loc[fa, ctx.stratum_field]} y {frame.loc[fb, ctx.stratum_field]})"
            loc = gpd.GeoSeries([g], crs=ctx.area_crs).to_crs(frame.crs).iloc[0]
            out.append(Finding("overlap", "OVERLAPPING_POLYGONS", "warning", lyr.name, [fa, fb],
                               f"Dos polígonos{label} se solapan {h:,.2f} ha.", location=loc,
                               values={"overlap_ha": round(float(h), 4)}))
    return out


# --- Comprobaciones entre capas ---------------------------------------------

def _area_union(ctx: Context, crs):
    polys = ctx.by_role("area") or ctx.by_role("strata")
    geoms = [g for lyr in polys for g in _geoms(lyr.frame, crs) if g is not None and not g.is_empty]
    valid = [shapely.make_valid(g) for g in geoms]
    return shapely.union_all(valid) if valid else None


@check("points_vs_area")
def points_vs_area(ctx: Context):
    """Puntos fuera del área, sobre el límite, cerca del borde o con coordenadas invertidas."""
    out = []
    if ctx.metric_crs is None:
        return out
    area = _area_union(ctx, ctx.metric_crs)
    area_geo = _area_union(ctx, 4326)
    if area is None:
        return out
    boundary = shapely.boundary(area)
    for lyr in ctx.by_role("points"):
        frame = lyr.frame
        arr = _geoms(frame, ctx.metric_crs)
        present = _present(arr)
        dist_edge = np.full(len(arr), np.nan)
        dist_edge[present] = shapely.distance(arr[present], boundary)
        inside = np.zeros(len(arr), bool)
        inside[present] = shapely.covers(area, arr[present])
        geo = _geoms(frame, 4326)
        for i in np.flatnonzero(present):
            fid = frame.index[i]
            d = float(dist_edge[i])
            if d <= ctx.boundary_tol_m:
                out.append(Finding("points_vs_area", "POINT_ON_BOUNDARY", "warning", lyr.name, [fid],
                                   f"El punto está sobre el límite (a {d:.2f} m); su pertenencia es ambigua.",
                                   location=frame.geometry.iloc[i], values={"distance_m": round(d, 3)}))
            elif not inside[i]:
                p = geo[i]
                swapped = shapely.Point(p.y, p.x)
                swap_inside = bool(area_geo is not None and abs(p.x) <= 90 and shapely.covers(area_geo, swapped))
                if swap_inside:
                    out.append(Finding("points_vs_area", "SWAPPED_COORDINATES", "warning", lyr.name, [fid],
                                       f"El punto cae fuera del área a {d:,.0f} m, pero con longitud y latitud "
                                       "intercambiadas cae dentro.", location=frame.geometry.iloc[i],
                                       values={"distance_m": round(d, 1), "swapped_lonlat": [p.y, p.x]}))
                else:
                    out.append(Finding("points_vs_area", "POINT_OUTSIDE_AREA", "warning", lyr.name, [fid],
                                       f"El punto cae fuera del área, a {d:,.0f} m del límite.",
                                       location=frame.geometry.iloc[i], values={"distance_m": round(d, 1)}))
            elif d <= ctx.edge_m:
                out.append(Finding("points_vs_area", "POINT_NEAR_EDGE", "info", lyr.name, [fid],
                                   f"El punto está a {d:.1f} m del límite (umbral {ctx.edge_m:g} m); "
                                   "la parcela puede salirse del área.", location=frame.geometry.iloc[i],
                                   values={"distance_m": round(d, 1)}))
    return out


@check("point_stratum")
def point_stratum(ctx: Context):
    """Estrato declarado en el punto frente al estrato del polígono que lo contiene."""
    out = []
    if not (ctx.stratum_field and ctx.point_stratum_field):
        return out
    for strata in ctx.by_role("strata"):
        if ctx.stratum_field not in strata.frame:
            continue
        for pts in ctx.by_role("points"):
            if ctx.point_stratum_field not in pts.frame or pts.frame.crs is None or strata.frame.crs is None:
                continue
            p = pts.frame[_present(_geoms(pts.frame))].to_crs(strata.frame.crs)
            joined = gpd.sjoin(p, strata.frame[[ctx.stratum_field, strata.frame.geometry.name]],
                               how="inner", predicate="within", lsuffix="pt", rsuffix="st")
            left = f"{ctx.point_stratum_field}_pt" if ctx.point_stratum_field == ctx.stratum_field else ctx.point_stratum_field
            right = f"{ctx.stratum_field}_st" if ctx.point_stratum_field == ctx.stratum_field else ctx.stratum_field
            counts = joined.groupby(level=0).size()
            for fid, row in joined.iterrows():
                if counts[fid] > 1:
                    continue  # en un solape de estratos: lo informa la comprobación de solapes
                if str(row[left]) != str(row[right]):
                    out.append(Finding("point_stratum", "WRONG_STRATUM", "warning", pts.name, [fid],
                                       f"El punto declara el estrato '{row[left]}' pero está dentro de '{row[right]}'.",
                                       location=pts.frame.geometry.loc[fid],
                                       values={"declared": str(row[left]), "mapped": str(row[right])}))
    return out


@check("overlap_with_other")
def overlap_with_other(ctx: Context):
    """Superficie del área o de los estratos dentro de otras capas (áreas protegidas, otros proyectos)."""
    out = []
    if ctx.area_crs is None:
        return out
    area = _area_union(ctx, ctx.area_crs)
    if area is None:
        return out
    total = shapely.area(area) / 10_000
    for other in ctx.by_role("other"):
        arr = _geoms(other.frame, ctx.area_crs)
        ok = _present(arr)
        if not ok.any():
            continue
        inter = shapely.intersection(area, shapely.union_all(shapely.make_valid(arr[ok])))
        ha = shapely.area(inter) / 10_000
        if ha > ctx.min_overlap_ha:
            loc = gpd.GeoSeries([inter], crs=ctx.area_crs).to_crs(other.frame.crs).iloc[0]
            out.append(Finding("overlap_with_other", "OVERLAP_WITH_OTHER_LAYER", "warning", other.name,
                               other.frame.index[ok].tolist(),
                               f"{ha:,.2f} ha del área ({100 * ha / total:.1f} %) quedan dentro de '{other.name}'.",
                               location=loc, values={"overlap_ha": round(float(ha), 4),
                                                     "share_pct": round(float(100 * ha / total), 3)}))
    return out


def run_checks(ctx: Context, names=None) -> list:
    findings = []
    for name, fn in REGISTRY.items():
        if names is None or name in names:
            findings.extend(fn(ctx))
    order = {s: i for i, s in enumerate(SEVERITIES)}
    return sorted(findings, key=lambda f: (order[f.severity], f.layer, f.code))
