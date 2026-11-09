"""Compare documented conservation areas with the fate of initial GIS cover."""
import hashlib
import json
import math
import re
from pathlib import Path

if __package__:
    from .class_area_checks import nonnegative
else:
    from class_area_checks import nonnegative

AMOUNT = r"((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)"
CLAIM = re.compile(
    r"conservation\s+of\s+" + AMOUNT + r"\s+hectares?\s+of\s+terrestrial\s+forests?\s+and\s+"
    + AMOUNT + r"\s+hectares?\s+of\s+mangroves?\b", re.I
)


def load_rules(filename):
    if not filename:
        return []
    manifest = Path(filename).expanduser().resolve()
    raw = json.loads(manifest.read_text(encoding="utf-8-sig"))
    if not isinstance(raw, dict) or raw.get("schema_version") != 1 or not isinstance(raw.get("checks"), list):
        raise ValueError("El control de conservación requiere schema_version=1 y una lista checks.")
    rules = []
    for rule in raw["checks"]:
        report = rule["report"]
        pdf = (manifest.parent / report["path"]).resolve()
        if (pdf.suffix.lower() != ".pdf" or type(report["page"]) is not int or report["page"] < 1
                or not rule["source"].strip() or not nonnegative(rule["absolute_tolerance_ha"])):
            raise ValueError("Configura el PDF, la página, la fuente y la tolerancia en ha.")
        if set(rule["domains"]) != {"forest", "mangrove"}:
            raise ValueError("Configura los dominios iniciales forest y mangrove.")
        domains = {}
        for name, spec in rule["domains"].items():
            path = (manifest.parent / spec["vector"]).resolve()
            if (path.suffix.lower() not in {".shp", ".geojson", ".gpkg"}
                    or (path.suffix.lower() == ".gpkg") != bool(spec.get("layer"))
                    or spec["area_unit"] not in {"ha", "m2"}
                    or not all(spec[k].strip() for k in ("class_field", "area_field", "retained_class"))):
                raise ValueError("Cada dominio requiere un vector, la clase retenida, el campo de área y su unidad.")
            losses = spec["loss_classes"]
            if (not isinstance(losses, list) or not losses or any(not v.strip() for v in losses)
                    or len({spec["retained_class"], *losses}) != len(losses)+1):
                raise ValueError("Configura clases de pérdida únicas y distintas de la clase retenida.")
            domains[name] = {**spec, "vector": path}
        if (domains["forest"]["vector"], domains["forest"].get("layer")) == (
                domains["mangrove"]["vector"], domains["mangrove"].get("layer")):
            raise ValueError("Los dominios iniciales deben usar capas distintas.")
        rules.append({**rule, "report": {**report, "path": pdf}, "domains": domains})
    return rules


def extract_claims(text):
    matches = list(CLAIM.finditer(" ".join(text.split())))
    if len(matches) != 1:
        raise ValueError("No se identificó una afirmación única de conservación de bosque y manglar.")
    values = [float(n.replace(",", "")) for n in matches[0].groups()]
    if not all(nonnegative(n) for n in values):
        raise ValueError("La superficie declarada no es finita.")
    return dict(zip(("forest", "mangrove"), values))


def read_claims(report):
    try:
        import fitz
    except ImportError as exc:
        raise ValueError("La lectura del PDF requiere PyMuPDF.") from exc
    payload = report["path"].read_bytes()
    try:
        with fitz.open(stream=payload, filetype="pdf") as pdf:
            claims = extract_claims(pdf[report["page"]-1].get_text())
    except (IndexError, RuntimeError) as exc:
        raise ValueError("No se pudo leer la página PDF configurada.") from exc
    return claims, {**report, "path": str(report["path"]), "sha256": hashlib.sha256(payload).hexdigest()}


def summarize(frame, spec):
    field, area_field = spec["class_field"], spec["area_field"]
    if (frame.empty or not {field, area_field} <= set(frame.columns)
            or frame.geometry.name in {field, area_field}):
        raise ValueError("La capa está vacía o carece de los campos configurados.")
    retained_class = spec["retained_class"]
    categories = [retained_class, *spec["loss_classes"]]
    if not frame[field].isin(categories).all():
        raise ValueError("Hay clases sin asignar o fuera del desglose configurado.")
    if not all(nonnegative(v) for v in frame[area_field]):
        raise ValueError("Hay atributos de área ausentes, negativos o no numéricos.")
    scale = 10000 if spec["area_unit"] == "m2" else 1
    components = []
    for category in categories:
        selected = frame.loc[frame[field] == category]
        components.append({"class": category, "area_ha": math.fsum(selected[area_field]) / scale,
                           "features": len(selected)})
    retained = components[0]["area_ha"]
    loss = math.fsum(c["area_ha"] for c in components[1:])
    return {"initial_domain_ha": math.fsum((retained, loss)), "retained_ha": retained, "loss_ha": loss,
            "features": len(frame), "geos_invalid_features": int((~frame.geometry.is_valid).sum()),
            "components": components}


def compare(rules, input_paths, max_features, issues, issue):
    results = []
    for rule in rules:
        label = rule["source"]
        detail = {"source": label, "absolute_tolerance_ha": rule["absolute_tolerance_ha"], "domains": {}}
        results.append(detail)
        try:
            if any(spec["vector"] not in input_paths for spec in rule["domains"].values()):
                raise ValueError("Las dos capas configuradas deben figurar entre las entradas.")
            claims, report = read_claims(rule["report"])
        except (OSError, ValueError) as exc:
            detail.update(status="blocked", reason=str(exc))
            issue(issues, "blocked", "CONSERVATION_CHECK_NOT_RUN", label, str(exc))
            continue
        detail.update(status="compared", report=report)
        for name, spec in rule["domains"].items():
            location = f"{label} :: {name}"
            row = {**spec, "vector": str(spec["vector"]), "reported_ha": claims[name]}
            detail["domains"][name] = row
            try:
                import geopandas as gpd

                frame = gpd.read_file(spec["vector"], layer=spec.get("layer"), rows=max_features+1)
                if len(frame) > max_features:
                    raise ValueError("La lectura de la capa es parcial.")
                summary = summarize(frame, spec)
            except (ImportError, OSError, ValueError, OverflowError, RuntimeError) as exc:
                detail["status"] = "partial"
                row.update(status="blocked", reason=str(exc))
                issue(issues, "blocked", "CONSERVATION_CHECK_NOT_RUN", location, str(exc))
                continue
            delta = claims[name] - summary["retained_ha"]
            initial_delta = claims[name] - summary["initial_domain_ha"]
            tol = rule["absolute_tolerance_ha"]
            row.update(summary, status="compared", reported_minus_retained_ha=delta,
                       reported_minus_initial_domain_ha=initial_delta,
                       reported_near_initial_domain=abs(initial_delta) <= tol)
            if delta > tol and summary["loss_ha"] > tol:
                issue(issues, "warning", "REPORTED_CONSERVATION_EXCEEDS_RETAINED_COVER", location,
                      f"Declaradas {claims[name]:.6f} ha; permanecen {summary['retained_ha']:.6f} ha "
                      f"en la clase inicial; transición a otras clases: {summary['loss_ha']:.6f} ha.")
    return results

