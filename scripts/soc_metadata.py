"""Extract a configured SOCeq PDF table and verify a bounded ToolC factor formula."""
import hashlib
import math
import re
import unicodedata

if __package__:
    from .formula_checks import formula_tokens, literal_number, split_top, strip_parens
else:
    from formula_checks import formula_tokens, literal_number, split_top, strip_parens


def key(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split()).strip(" .")


def co2_unit(value):
    unit = key(value).replace("−", "-").replace(" ", "").replace("·", "")
    if unit in {"tco2eha-1", "tco2e/ha"}:
        return "tCO2e/ha"
    if unit in {"tco2eha-1year-1", "tco2e/ha/year", "tco2e/ha/año", "tco2eha-1año-1"}:
        return "tCO2e/ha/year"
    raise ValueError(f"Unidad SOCeq no reconocida: {value}.")


def extract_table(text, heading):
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    hits = [i for i, line in enumerate(lines) if key(line) == key(heading)]
    if len(hits) != 1:
        raise ValueError("La ficha SOCeq debe tener un encabezado único en la página configurada.")
    following = lines[hits[0]+1:]
    end = next((i for i, line in enumerate(following) if key(line) == "data / parameter"), len(following))
    block = following[:end]

    def field(start, stop):
        starts = [i for i, line in enumerate(block) if key(line) == start]
        stops = [i for i, line in enumerate(block) if key(line).startswith(stop)]
        if len(starts) != 1 or len(stops) != 1 or stops[0] <= starts[0]+1:
            raise ValueError(f"No se pudo delimitar el campo del MR: {start}.")
        return " ".join(block[starts[0]+1:stops[0]])

    header = field("data unit", "description")
    source = field("source of data used", "value (s)")
    applied = field("value (s)", "indicate what the data are")
    match = re.fullmatch(r"([0-9]+(?:[.,][0-9]+)?)\s+(.+)", applied)
    if not match:
        raise ValueError("No se pudo leer el valor aplicado y su unidad en la ficha SOCeq.")
    return {"source": source, "header_unit_text": header, "header_unit": co2_unit(header),
            "applied_text": applied, "applied_value": float(match[1].replace(",", ".")),
            "applied_unit": co2_unit(match[2])}


def read_report(config):
    try:
        import fitz
    except ImportError as exc:
        raise ValueError("La lectura automática de la ficha requiere PyMuPDF.") from exc
    try:
        payload = config["path"].read_bytes()
        with fitz.open(stream=payload, filetype="pdf") as doc:
            table = extract_table(doc[config["page"]-1].get_text(), config["heading"])
            duration = " ".join(doc[config["duration_page"]-1].get_text().split())
    except (IndexError, RuntimeError) as exc:
        raise ValueError("No se pudo leer la página PDF configurada.") from exc
    parts = duration.split(" ".join(config["duration_heading"].split()))
    if len(parts) != 2:
        raise ValueError("No se pudo identificar el pasaje que documenta el horizonte del COS.")
    horizons = {int(v) for v in re.findall(r"\bover\s+(\d+)\s+years\b", parts[1][:900], re.I)}
    if len(horizons) != 1 or min(horizons) < 1:
        raise ValueError("No se pudo identificar un horizonte único en años en el pasaje del MR.")
    return {**table, "duration_years": horizons.pop(), "path": str(config["path"]),
            "sha256": hashlib.sha256(payload).hexdigest(),
            "page": config["page"], "duration_page": config["duration_page"]}


def reference(tokens, expected):
    tokens = strip_parens(tokens)
    return (len(tokens) == 1 and tokens[0][1:] == ("OPERAND", "RANGE")
            and tokens[0][0].replace("$", "") == expected)


def verified_formula(factor, conversion, stock_cell, conversion_cell, years):
    def terms(formula, op):
        if not isinstance(formula, str):
            return None
        pieces, operators = split_top(strip_parens(formula_tokens(formula)),
                                      {("OPERATOR-INFIX", v) for v in ("+", "-", "*", "/", "^", "&")})
        return pieces if operators == [op] else None

    fraction = terms(conversion, "/")
    if not fraction or literal_number(fraction[0]) != 44 or literal_number(fraction[1]) != 12:
        return False
    product = terms(factor, "*")
    if not product:
        return False
    for left, right in (product, product[::-1]):
        if reference(right, conversion_cell):
            division, ops = split_top(strip_parens(left), {("OPERATOR-INFIX", "/")})
            return ops == ["/"] and reference(division[0], stock_cell) and literal_number(division[1]) == years
    return False


def compare(rule, formulas, read, issues, issue, label):
    mr = read_report(rule["report"])
    stock, conversion, factor = (read(rule[k]) for k in ("stock", "conversion", "factor"))
    location = rule["stock_metadata"]
    if location["sheet"] not in formulas.sheetnames:
        raise ValueError("No existe la hoja configurada para la fuente del stock.")
    annotation = formulas[location["sheet"]][location["cell"]].value
    match = re.fullmatch(r"\s*tC\s*(?:/\s*ha|ha(?:\s*[-−]\s*1)?)\s+(.+?)\s*",
                         annotation if isinstance(annotation, str) else "", re.I)
    if not match:
        raise ValueError("No se pudo identificar una unidad de stock y su fuente en ToolC.")
    if not verified_formula(factor["formula"], conversion["formula"], stock["cell"], conversion["cell"],
                            mr["duration_years"]):
        raise ValueError("La fórmula SOCeq no corresponde a stock dividido por el horizonte en años y convertido por 44/12.")
    reconstructed = stock["value"] / mr["duration_years"] * (44/12)
    if not (math.isclose(conversion["value"], 44/12, rel_tol=1e-9)
            and math.isclose(factor["value"], reconstructed, rel_tol=1e-9, abs_tol=1e-9)):
        raise ValueError("El valor guardado del factor o de la conversión no reproduce la fórmula.")
    workbook_unit = "tCO2e/ha/year"
    source = match[1]
    comparisons = {
        "source_matches": key(source) == key(mr["source"]),
        "header_unit_matches": mr["header_unit"] == workbook_unit,
        "applied_unit_matches": mr["applied_unit"] == workbook_unit,
        "applied_value_matches": abs(mr["applied_value"] - reconstructed) <= rule["absolute_tolerance"],
    }
    messages = {
        "source_matches": ("SOC_FACTOR_SOURCE_MISMATCH", f"Fuente declarada en el MR: {mr['source']}; anotación del stock en ToolC: {source}."),
        "header_unit_matches": ("SOC_FACTOR_HEADER_UNIT_MISMATCH", f"Unidad de la ficha del MR: {mr['header_unit']}; fórmula de ToolC: {workbook_unit}."),
        "applied_unit_matches": ("SOC_FACTOR_APPLIED_UNIT_MISMATCH", f"Unidad del valor aplicado del MR: {mr['applied_unit']}; fórmula de ToolC: {workbook_unit}."),
        "applied_value_matches": ("SOC_FACTOR_APPLIED_VALUE_MISMATCH", f"Valor aplicado del MR: {mr['applied_value']}; ToolC: {reconstructed:.6f}."),
    }
    for field, matches in comparisons.items():
        if not matches:
            code, message = messages[field]
            issue(issues, "warning", code, label, message)
    return {"status": "matches" if all(comparisons.values()) else "flagged", "report": mr,
            "workbook_factor": {"source": source, "unit": workbook_unit, "reconstructed": reconstructed,
                                "stock_metadata": {**location, "text": annotation},
                                "stock": stock, "conversion": conversion, "factor": factor},
            "comparisons": comparisons}

