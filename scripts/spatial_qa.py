#!/usr/bin/env python3
"""GeoQA espacial: comprobaciones deterministas, propuestas de corrección e informe PDF.

Ejemplo:
    python scripts/spatial_qa.py --area limite.gpkg --strata estratos.gpkg --stratum-field stratum \\
        --points parcelas.gpkg --point-stratum-field stratum --other area_protegida.gpkg \\
        --out QA/espacial_01 --pdf --aplicar

Nunca modifica las entradas. Con --aplicar escribe copias corregidas solo con las
propuestas automáticas; todo lo demás queda en la cola de revisión humana.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import geopandas as gpd

try:
    from . import qa_agent, spatial_checks
except ImportError:
    import qa_agent
    import spatial_checks

VERSION = "0.2.0"
SEVERITY_FILL = {"blocked": "#f4c7c3", "warning": "#fbe3c4", "info": "#eef1ee"}
SEVERITY_ES = {"blocked": "Bloqueo", "warning": "Advertencia", "info": "Información"}
DECISION_ES = {qa_agent.AUTO: "Automática", qa_agent.REVIEW: "Revisión humana", qa_agent.INFO: "Informativa"}


def read_layer(path: str, role: str, name: str | None = None) -> spatial_checks.Layer:
    p = Path(path).expanduser().resolve()
    frame = gpd.read_file(p)
    return spatial_checks.Layer(name or p.stem, frame, role)


def build_context(opts) -> spatial_checks.Context:
    layers = {}
    for role, paths in (("area", opts.area), ("strata", opts.strata), ("points", opts.points), ("other", opts.other)):
        for path in paths or []:
            lyr = read_layer(path, role)
            if lyr.name in layers:
                lyr.name = f"{lyr.name}_{role}"
            layers[lyr.name] = lyr
    if not layers:
        raise ValueError("Indique al menos una capa (--area, --strata, --points u --other).")
    metric, area = spatial_checks.local_crs([lyr.frame for lyr in layers.values()])
    return spatial_checks.Context(layers=layers, metric_crs=metric, area_crs=area,
                                  stratum_field=opts.stratum_field,
                                  point_stratum_field=opts.point_stratum_field or opts.stratum_field,
                                  edge_m=opts.edge_m, boundary_tol_m=opts.boundary_tol_m)


def finding_rows(proposals):
    rows = []
    for i, p in enumerate(proposals, start=1):
        f = p.finding
        rows.append({
            "id": i, "severity": f.severity, "code": f.code, "check": f.check, "layer": f.layer,
            "fids": ";".join(str(x) for x in f.fids), "detail": f.detail,
            "decision": p.decision, "action": p.action, "rationale": p.rationale,
            "before": p.before, "after": p.after, "applied": p.applied,
        })
    return rows


def locations(proposals, ctx):
    recs, geoms = [], []
    for i, p in enumerate(proposals, start=1):
        f = p.finding
        if f.location is None:
            continue
        crs = ctx.layers[f.layer].frame.crs
        g = f.location if crs is None else gpd.GeoSeries([f.location], crs=crs).to_crs(4326).iloc[0]
        recs.append({"id": i, "severity": f.severity, "code": f.code, "layer": f.layer,
                     "decision": p.decision, "detail": f.detail})
        geoms.append(g)
    return gpd.GeoDataFrame(recs, geometry=geoms, crs=4326) if recs else None


def problem_map(ctx, locs, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(7.2, 5.4), dpi=150)
    palette = {"area": "#d9e7dc", "strata": "#cfe3cf", "other": "#f2d0a9"}
    for lyr in ctx.layers.values():
        if lyr.frame.crs is None or lyr.frame.empty:
            continue
        g = lyr.frame[~lyr.frame.geometry.isna()].to_crs(4326)
        if lyr.role == "points":
            g.plot(ax=ax, color="#2f5d50", markersize=6, zorder=3)
        elif lyr.role == "area":
            g.boundary.plot(ax=ax, color="#1f2a24", linewidth=1.2, zorder=2)
        else:
            g.plot(ax=ax, color=palette.get(lyr.role, "#dddddd"), edgecolor="white", linewidth=0.6,
                   alpha=0.8 if lyr.role == "other" else 1, zorder=1)
    colours = {"blocked": "#c1121f", "warning": "#e07b00", "info": "#5b6660"}
    if locs is not None:
        for _, r in locs.iterrows():
            pt = r.geometry.representative_point()
            if r.geometry.geom_type != "Point":
                gpd.GeoSeries([r.geometry], crs=4326).plot(ax=ax, color=colours[r["severity"]], alpha=0.6, zorder=4)
            ax.scatter([pt.x], [pt.y], s=90, facecolor="white", edgecolor=colours[r["severity"]], linewidth=1.6, zorder=5)
            ax.annotate(str(r["id"]), (pt.x, pt.y), ha="center", va="center", fontsize=7, fontweight="bold",
                        color=colours[r["severity"]], zorder=6)
    from matplotlib.lines import Line2D
    handles = [Line2D([], [], marker="o", linestyle="", markersize=8, markerfacecolor="white",
                      markeredgecolor=colours[k], markeredgewidth=1.6, label=SEVERITY_ES[k])
               for k in ("blocked", "warning", "info") if locs is not None and (locs["severity"] == k).any()]
    if handles:
        ax.legend(handles=handles, loc="upper left", bbox_to_anchor=(1.01, 1), frameon=False, fontsize=8,
                  title="Gravedad", title_fontsize=8)
    ax.set_axis_off()
    ax.set_aspect("equal")
    fig.tight_layout()
    fig.savefig(path, dpi=150, facecolor="white")
    plt.close(fig)


def pdf(report, rows, ctx, map_png, path):
    from xml.sax.saxutils import escape

    import pandas as pd
    try:
        from .pdf_report import Figure, Heading, PageBreakBlock, ReportStyle, TableBlock, Text, build_report
    except ImportError:
        from pdf_report import Figure, Heading, PageBreakBlock, ReportStyle, TableBlock, Text, build_report

    def tag(kind, text):
        colour = {"A": "#2f5d50", "G": "#5b6660", "M": "#b42318"}[kind]
        return f'<font color="{colour}"><b>[{kind}]</b></font> {text}'

    s = report["summary"]
    blocks = [
        Text(tag("G", "Clave de origen de cada bloque: <b>[A]</b> dato calculado automáticamente a partir de las "
                      "capas; <b>[G]</b> texto genérico de la herramienta, igual en todos los informes; <b>[M]</b> "
                      "apartado que debe completar la persona que revisa.")),
        Heading("1. Resumen"),
        Text(tag("A", f"Capas: {', '.join(f'{escape(n)} ({l.role}, {len(l.frame)} entidades)' for n, l in ctx.layers.items())}. "
                      f"Distancias en {report['crs']['distances']}; superficies en {report['crs']['areas']}. "
                      f"Hallazgos: {s['findings']} ({s['by_severity_es']}). Decisiones: {s['by_decision_es']}.")),
        Heading("2. Hallazgos"),
        Text(tag("A", "Una fila por hallazgo; el color indica la gravedad. El número de la primera columna es el "
                      "del mapa de ubicación.")),
    ]
    def brk(value, width=15):
        """Parte identificadores largos por los guiones bajos (Paragraph corta palabras a mitad)."""
        lines, cur = [], ""
        for part in escape(str(value)).split("_"):
            piece = part if not cur else f"{cur}_{part}"
            if cur and len(piece) > width:
                lines.append(cur + "_")
                cur = part
            else:
                cur = piece
        return "<br/>".join(lines + [cur])

    t = pd.DataFrame([{"N.º": r["id"], "Gravedad": SEVERITY_ES[r["severity"]], "Código": brk(r["code"]),
                       "Capa": brk(r["layer"], 11), "FID": r["fids"].replace(";", ", ") or "capa", "Detalle": escape(r["detail"]),
                       "Decisión": DECISION_ES[r["decision"]]} for r in rows])
    if len(t):
        sev = {SEVERITY_ES[k]: v for k, v in SEVERITY_FILL.items()}
        blocks.append(TableBlock(t, caption="Tabla 1. Hallazgos.", highlight=lambda row: sev[row["Gravedad"]],
                                 col_widths=[0.05, 0.12, 0.19, 0.13, 0.07, 0.31, 0.13]))
    else:
        blocks.append(Text(tag("A", "No se encontró ningún problema con las comprobaciones ejecutadas.")))
    if map_png and Path(map_png).exists():
        blocks.append(Figure(map_png, caption="Figura 1. Ubicación de los hallazgos (números de la tabla 1), en EPSG:4326.",
                             width_fraction=0.9))
    blocks += [PageBreakBlock(), Heading("3. Propuestas de corrección")]
    props = [r for r in rows if r["decision"] != qa_agent.INFO]
    if props:
        blocks.append(Text(tag("G", "Automática: corrección inequívoca, aplicada solo en una copia si se usó "
                                    "--aplicar. Revisión humana: la corrección depende de un criterio que los datos "
                                    "no resuelven. Las entradas no se modifican en ningún caso.")))
        p = pd.DataFrame([{"N.º": r["id"], "Decisión": DECISION_ES[r["decision"]], "Acción propuesta": escape(r["action"]),
                           "Motivo": escape(r["rationale"]), "Aplicada": "Sí" if r["applied"] else "No"} for r in props])
        blocks.append(TableBlock(p, caption="Tabla 2. Propuestas y motivo de cada decisión.",
                                 highlight=lambda row: "#d7eadf" if row["Decisión"] == "Automática" else False,
                                 col_widths=[0.06, 0.14, 0.26, 0.44, 0.10]))
    blocks += [
        Heading("4. Conclusión del revisor"),
        Text(tag("M", "Valoración de los hallazgos y de su efecto sobre las superficies y parcelas declaradas: "
                      "______________________________________________")),
        Text(tag("M", "Decisión sobre cada caso de la cola de revisión (N.º, decisión, fuente): "
                      "______________________________________________")),
        Heading("5. Limitaciones"),
        Text(tag("G", "Los hallazgos son señales técnicas, no hallazgos de auditoría ni declaraciones de conformidad. "
                      "Las distancias se miden en la zona UTM local y las superficies en una proyección de igual "
                      "área centrada en los datos. Un punto sobre el límite o fuera del área puede ser correcto si "
                      "el límite está mal digitalizado; por eso esos casos no se corrigen solos.")),
    ]
    style = ReportStyle(page_label="Página {page} de {total}")
    build_report(path, "Control de calidad espacial", blocks,
                 subtitle=f"GeoQA espacial {VERSION} · {report['run_utc'][:10]}",
                 footer="geoqa-precheck · informe técnico, no dictamen de auditoría", style=style)


def _laea_label(crs) -> str:
    p = crs.to_dict()
    return f"LAEA centrada en lat {p.get('lat_0', 0):.4f}, lon {p.get('lon_0', 0):.4f}"


def run(opts) -> dict:
    out = Path(opts.out).expanduser().resolve()
    for raw in (opts.area or []) + (opts.strata or []) + (opts.points or []) + (opts.other or []):
        src = Path(raw).expanduser().resolve().parent
        if out == src or src in out.parents:
            raise ValueError("--out debe estar fuera de las carpetas de las capas de entrada.")
    if out.exists():
        raise FileExistsError("--out debe ser una carpeta nueva.")
    ctx = build_context(opts)
    findings = spatial_checks.run_checks(ctx)
    proposals = qa_agent.interpret(findings, ctx)
    out.mkdir(parents=True)
    written = qa_agent.apply_automatic(proposals, ctx, out / "corregidas") if opts.aplicar else {}
    rows = finding_rows(proposals)
    fields = list(rows[0]) if rows else ["id"]
    for name, subset in (("hallazgos.csv", rows),
                         ("registro_cambios.csv", [r for r in rows if r["decision"] != qa_agent.INFO]),
                         ("revision_humana.csv", [r for r in rows if r["decision"] == qa_agent.REVIEW])):
        with (out / name).open("w", newline="", encoding="utf-8-sig") as fh:
            w = csv.DictWriter(fh, fieldnames=fields)
            w.writeheader()
            w.writerows(subset)
    locs = locations(proposals, ctx)
    if locs is not None:
        locs.to_file(out / "hallazgos.gpkg", layer="hallazgos", driver="GPKG")
    sev = Counter(r["severity"] for r in rows)
    dec = Counter(r["decision"] for r in rows)
    report = {
        "tool": "geoqa-precheck spatial_qa", "version": VERSION,
        "run_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "inputs": {n: {"role": l.role, "features": len(l.frame),
                       "crs": None if l.frame.crs is None else l.frame.crs.to_string()} for n, l in ctx.layers.items()},
        "crs": {"distances": None if ctx.metric_crs is None else ctx.metric_crs.to_string(),
                "areas": None if ctx.area_crs is None else _laea_label(ctx.area_crs)},
        "parameters": {"edge_m": ctx.edge_m, "boundary_tol_m": ctx.boundary_tol_m,
                       "stratum_field": ctx.stratum_field, "point_stratum_field": ctx.point_stratum_field,
                       "aplicar": bool(opts.aplicar)},
        "summary": {"findings": len(rows), "by_severity": dict(sev), "by_decision": dict(dec),
                    "by_severity_es": ", ".join(f"{SEVERITY_ES[k].lower()}: {v}" for k, v in sev.items()) or "ninguno",
                    "by_decision_es": ", ".join(f"{DECISION_ES[k].lower()}: {v}" for k, v in dec.items()) or "ninguna"},
        "corrected_copies": written, "findings": rows,
    }
    (out / "resumen.json").write_text(json.dumps(report, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    if opts.pdf:
        map_png = out / "mapa_hallazgos.png"
        problem_map(ctx, locs, map_png)
        pdf(report, rows, ctx, map_png, out / "informe_qa.pdf")
    return report


def main(argv=None):
    ap = argparse.ArgumentParser(description="GeoQA espacial: comprobaciones, propuestas de corrección e informe.")
    ap.add_argument("--area", action="append", help="Límite del proyecto (polígonos). Repetible.")
    ap.add_argument("--strata", action="append", help="Estratos (polígonos). Repetible.")
    ap.add_argument("--points", action="append", help="Parcelas o puntos de verificación. Repetible.")
    ap.add_argument("--other", action="append", help="Capas con las que no debería solaparse (áreas protegidas...).")
    ap.add_argument("--stratum-field", help="Campo de estrato en la capa de estratos.")
    ap.add_argument("--point-stratum-field", help="Campo de estrato declarado en los puntos (por defecto el mismo).")
    ap.add_argument("--edge-m", type=float, default=30.0, help="Distancia al límite para avisar de parcelas en el borde.")
    ap.add_argument("--boundary-tol-m", type=float, default=0.5, help="Distancia por debajo de la cual un punto está sobre el límite.")
    ap.add_argument("--aplicar", action="store_true", help="Escribe copias corregidas con las propuestas automáticas.")
    ap.add_argument("--pdf", action="store_true", help="Genera informe_qa.pdf y mapa_hallazgos.png.")
    ap.add_argument("--out", required=True, help="Carpeta nueva de resultados, fuera de las entradas.")
    opts = ap.parse_args(argv)
    try:
        report = run(opts)
        print(json.dumps({"output": str(Path(opts.out).resolve()), "summary": {
            k: v for k, v in report["summary"].items() if not k.endswith("_es")}}, ensure_ascii=False))
        return 0
    except Exception as exc:
        print(f"ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
