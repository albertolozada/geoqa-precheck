"""Trace documented reduction claims to stored and reconstructed Excel values."""
import hashlib
import json
import re
from contextlib import ExitStack
from decimal import Decimal, ROUND_HALF_UP, localcontext
from pathlib import Path

if __package__:
    from .class_area_checks import checked_cells
    from .formula_checks import formula_tokens, numeric, split_top, strip_parens
    from .monitoring_period_checks import endpoint
else:
    from class_area_checks import checked_cells
    from formula_checks import formula_tokens, numeric, split_top, strip_parens
    from monitoring_period_checks import endpoint

CLAIM = r"by\s+([0-9]+(?:\.[0-9]+)?)\s+hectares?\s+during\s+(?:the\s+)?(\d{4})\s*[-–—]\s*(\d{4})\s+period"
SENTENCE = re.compile(r"reducing\s+deforestation\s+" + CLAIM + r"(?:\s+and\s+" + CLAIM + r")?\s*\(([^()]+)\)", re.I)
FIELDS = ("result_cell", "baseline_cell", "observed_cell", "start_cell", "end_cell")


def load_rules(filename):
    if not filename:
        return []
    manifest = Path(filename).expanduser().resolve()
    payload = json.loads(manifest.read_text(encoding="utf-8-sig"))
    if not isinstance(payload, dict) or payload.get("schema_version") != 1 or not isinstance(payload.get("checks"), list):
        raise ValueError("El cotejo de reducciones requiere schema_version=1 y una lista checks.")
    rules = []
    for entry in payload["checks"]:
        report = entry["report"]
        pdf = (manifest.parent / report["path"]).resolve()
        if (pdf.suffix.lower() != ".pdf" or type(report["page"]) is not int or report["page"] < 1
                or not entry["source"].strip()):
            raise ValueError("Configura el PDF, su página y la referencia del contraste.")
        books = []
        seen = set()
        if not isinstance(entry["books"], list) or len(entry["books"]) < 2:
            raise ValueError("Configura el libro citado y al menos un libro de contraste.")
        for book in entry["books"]:
            path = (manifest.parent / book["path"]).resolve()
            annex = book["annex"].strip()
            if (path.suffix.lower() not in {".xlsx", ".xlsm"} or not annex or not book["sheet"].strip()
                    or annex.casefold() in seen or path in {b["path"] for b in books}
                    or not isinstance(book["candidates"], list) or not book["candidates"]):
                raise ValueError("Cada libro debe tener una ruta y un anexo únicos, hoja y celdas candidatas.")
            seen.add(annex.casefold())
            candidates = []
            outputs = set()
            for candidate in book["candidates"]:
                coordinates = dict(zip(FIELDS, checked_cells([candidate[k] for k in FIELDS])))
                if coordinates["result_cell"] in outputs:
                    raise ValueError("Hay una celda de resultado repetida.")
                outputs.add(coordinates["result_cell"])
                candidates.append(coordinates)
            books.append({**book, "annex": annex, "path": path, "candidates": candidates})
        rules.append({**entry, "report": {**report, "path": pdf}, "books": books})
    return rules


def extract_claims(text):
    matches = list(SENTENCE.finditer(" ".join(text.split())))
    if len(matches) != 1:
        raise ValueError("No se encontró una declaración única con importes, años y anexo en la página PDF.")
    groups = matches[0].groups()
    claims = []
    for value, start, end in (groups[:3], groups[3:6]):
        if value is None:
            continue
        if int(start) > int(end):
            raise ValueError("El intervalo declarado tiene años invertidos.")
        claims.append({"amount_ha": value, "start_year": int(start), "end_year": int(end)})
    return groups[-1].strip(), claims


def read_claims(report):
    try:
        import fitz
    except ImportError as exc:
        raise ValueError("La lectura del PDF requiere PyMuPDF.") from exc
    data = report["path"].read_bytes()
    try:
        with fitz.open(stream=data, filetype="pdf") as pdf:
            annex, claims = extract_claims(pdf[report["page"]-1].get_text())
    except (IndexError, RuntimeError) as exc:
        raise ValueError("No se pudo leer la página PDF configurada.") from exc
    return annex, claims, {**report, "path": str(report["path"]), "sha256": hashlib.sha256(data).hexdigest()}


def direct_difference(formula, baseline, observed):
    if not isinstance(formula, str):
        return False
    tokens = strip_parens(formula_tokens(formula))
    tokens = [(v.replace("$", "") if s == "RANGE" else v, k, s) for v,k,s in tokens]
    if tokens[:1] == [("+", "OPERATOR-PREFIX", "")]:
        tokens = strip_parens(tokens[1:])
    parts, ops = split_top(tokens, {("OPERATOR-INFIX", "-")})
    return ops == ["-"] and [strip_parens(p) for p in parts] == [
        [(baseline, "OPERAND", "RANGE")], [(observed, "OPERAND", "RANGE")]
    ]


def read_candidates(book):
    from openpyxl import load_workbook

    candidates = []
    with ExitStack() as stack:
        views = []
        for cached in (False, True):
            stream = stack.enter_context(book["path"].open("rb"))
            view = load_workbook(stream, read_only=True, data_only=cached, keep_links=False)
            stack.callback(view.close)
            if book["sheet"] not in view.sheetnames:
                raise ValueError(f"Falta la hoja {book['sheet']} en {book['annex']}.")
            views.append(view[book["sheet"]])
        formulas, values = views
        def formula_at(cell):
            value = formulas[cell]
            return value.value if value.data_type == "f" and isinstance(value.value, str) else None

        for row in book["candidates"]:
            raw_cell = formulas[row["result_cell"]]
            stored = values[row["result_cell"]].value
            baseline = values[row["baseline_cell"]].value
            observed = values[row["observed_cell"]].value
            left_kind, left = endpoint(values[row["start_cell"]].value)
            right_kind, right = endpoint(values[row["end_cell"]].value)
            if left_kind is None or left_kind != right_kind or left > right:
                raise ValueError(f"Periodo no verificable para {book['annex']}!{row['result_cell']}.")
            start_year, end_year = (left.year, right.year) if left_kind == "date" else (left, right)
            derived = baseline - observed if numeric(baseline) and numeric(observed) else None
            candidates.append({**row, "annex": book["annex"], "workbook": str(book["path"]), "sheet": book["sheet"],
                "stored_kind": "formula" if raw_cell.data_type == "f" else "blank" if raw_cell.value is None else "value",
                "stored_ha": stored if numeric(stored) else None,
                "result_formula": raw_cell.value if isinstance(raw_cell.value, str) and raw_cell.data_type == "f" else None,
                "result_formula_matches_difference": raw_cell.data_type == "f" and
                    direct_difference(raw_cell.value, row["baseline_cell"], row["observed_cell"]),
                "baseline_formula": formula_at(row["baseline_cell"]),
                "observed_formula": formula_at(row["observed_cell"]),
                "baseline_ha": baseline if numeric(baseline) else None,
                "observed_ha": observed if numeric(observed) else None,
                "reconstructed_ha": derived if numeric(derived) else None, "period_kind": left_kind,
                "start": left.isoformat() if left_kind == "date" else left,
                "end": right.isoformat() if right_kind == "date" else right,
                "start_year": start_year, "end_year": end_year})
    return candidates


def rounded_match(value, reported):
    if not numeric(value):
        return False
    expected = Decimal(reported)
    with localcontext() as context:
        context.prec = 350 + max(0, -expected.as_tuple().exponent)
        return Decimal(str(value)).quantize(Decimal(1).scaleb(expected.as_tuple().exponent),
                                            rounding=ROUND_HALF_UP) == expected


def compare(rules, input_paths, issues, issue):
    results = []
    for rule in rules:
        detail = {"source": rule["source"]}
        results.append(detail)
        try:
            if any(book["path"] not in input_paths for book in rule["books"]):
                raise ValueError("Todos los libros configurados deben figurar entre las entradas.")
            annex, claims, report = read_claims(rule["report"])
            if annex.casefold() not in {book["annex"].casefold() for book in rule["books"]}:
                raise ValueError(f"El anexo citado en el PDF ({annex}) no coincide con los anexos configurados.")
            candidates = [row for book in rule["books"] for row in read_candidates(book)]
        except (OSError, ValueError) as exc:
            detail.update(status="blocked", reason=str(exc))
            issue(issues, "blocked", "REPORTED_REDUCTION_CHECK_NOT_RUN", rule["source"], str(exc))
            continue
        detail.update(status="compared", report=report, cited_annex=annex, candidates=candidates, claims=claims)
        for claim in claims:
            value = claim["amount_ha"]
            period = (claim["start_year"], claim["end_year"])
            hits = []
            for row in candidates:
                stored = rounded_match(row["stored_ha"], value)
                reconstructed = rounded_match(row["reconstructed_ha"], value)
                if stored or reconstructed:
                    hits.append({"annex": row["annex"], "cell": row["result_cell"], "stored_match": stored,
                                 "reconstructed_match": reconstructed,
                                 "year_labels_match": (row["start_year"], row["end_year"]) == period})
            claim["matches"] = hits
            label = f"{rule['source']} :: {value} ha, {period[0]}-{period[1]}"
            cited = [r for r in hits if r["stored_match"] and r["annex"].casefold() == annex.casefold()]
            if not cited:
                issue(issues, "warning", "REPORTED_REDUCTION_NOT_STORED_IN_CITED_ANNEX", label,
                      f"No coincide con ningún resultado guardado en las celdas configuradas de {annex}.")
            stored_hits = [r for r in hits if r["stored_match"]]
            period_evidence = cited or stored_hits
            if period_evidence and not any(r["year_labels_match"] for r in period_evidence):
                locations = ", ".join(f"{r['annex']}!{r['cell']}" for r in period_evidence)
                issue(issues, "warning", "REPORTED_REDUCTION_PERIOD_MISMATCH", label,
                      f"Coincidencia numérica en {locations}, con años distintos de los declarados.")
    return results

