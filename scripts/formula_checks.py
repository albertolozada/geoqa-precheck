"""Optional checks against explicitly configured Excel ranges."""
import json
import math
import operator
import re
from calendar import monthrange
from contextlib import ExitStack
from datetime import date
from decimal import Decimal
from pathlib import Path

MAX_CELLS_PER_RULE = 100_000
IMPACT_CHECKS = {"zero_floor_impact", "zero_floor_leakage_impact"}


def documented_months(period):
    start, end = date.fromisoformat(period["start"]), date.fromisoformat(period["end"])
    months = (end.year - start.year) * 12 + end.month - start.month
    anniversary = min(start.day, monthrange(end.year, end.month)[1])
    if not (1 <= months <= 12 and end.day == anniversary):
        raise ValueError("El prorrateo requiere un tramo documentado de 1 a 12 meses completos.")
    return months


def load_rules(filename):
    if not filename:
        return {}
    from openpyxl.utils.cell import range_boundaries

    manifest = Path(filename).expanduser().resolve()
    data = json.loads(manifest.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or data.get("schema_version") != 1 or not isinstance(data.get("checks"), list):
        raise ValueError("El manifiesto de fórmulas requiere schema_version=1 y una lista checks.")
    rules = {}
    seen = set()
    for row in data["checks"]:
        path = (manifest.parent / row["path"]).resolve()
        sheet, address, check = row["sheet"], row["range"], row["check"]
        if path.suffix.lower() not in {".xlsx", ".xlsm"} or not sheet.strip() or not row["source"].strip():
            raise ValueError("Cada regla de fórmulas requiere un libro, una hoja y una fuente.")
        if check not in {"expected_formula", "zero_floor", "monthly_proration", "embedded_parameters",
                         *IMPACT_CHECKS}:
            raise ValueError(f"Control de fórmulas desconocido: {check}")
        bounds = range_boundaries(address)
        left, top, right, bottom = bounds
        if (None in bounds or not (1 <= left <= right <= 16384 and 1 <= top <= bottom <= 1048576)
                or (right - left + 1) * (bottom - top + 1) > MAX_CELLS_PER_RULE):
            raise ValueError(f"Rango de fórmulas no válido o demasiado grande: {address}")
        key = (path, sheet, bounds, check)
        if key in seen:
            raise ValueError(f"Regla de fórmulas repetida: {sheet}!{address} ({check})")
        seen.add(key)
        rule = {**row, "bounds": bounds}
        if check == "monthly_proration":
            rule["expected_months"] = documented_months(row["period"])
        if check in IMPACT_CHECKS:
            tolerance = row["absolute_tolerance"]
            if (type(tolerance) not in (int, float) or not math.isfinite(tolerance)
                    or tolerance < 0 or not row["unit"].strip()):
                raise ValueError("El impacto del truncamiento requiere unidad y tolerancia no negativa.")
        if check == "zero_floor_leakage_impact":
            from openpyxl.utils.cell import coordinate_to_tuple

            refs = []
            for field in ("baseline_leakage_cell", "project_leakage_cell"):
                cell = row[field].upper().replace("$", "")
                r, c = coordinate_to_tuple(cell)
                if not (1 <= r <= 1048576 and 1 <= c <= 16384):
                    raise ValueError("Referencia de fugas fuera de los límites de Excel.")
                rule[field] = cell
                refs.append((r, c))
            if left != right or top != bottom or len({*refs, (top, left)}) != 3:
                raise ValueError("Indica una celda de resultado y dos celdas de fugas distintas.")
        rules.setdefault(path, []).append(rule)
    return rules


def split_top(tokens, separators):
    """Split on operators or function argument separators at depth zero."""
    depth = 0
    parts, operators, start = [], [], 0
    for i, (value, kind, subtype) in enumerate(tokens):
        if subtype == "OPEN":
            depth += 1
        elif subtype == "CLOSE":
            depth -= 1
        elif depth == 0 and (kind, value) in separators:
            parts.append(tokens[start:i])
            operators.append(value)
            start = i + 1
    return [*parts, tokens[start:]], operators


def strip_parens(tokens):
    while tokens and tokens[0] == ("(", "PAREN", "OPEN") and tokens[-1] == (")", "PAREN", "CLOSE"):
        depth = 0
        for i, (_, _, subtype) in enumerate(tokens):
            depth += (subtype == "OPEN") - (subtype == "CLOSE")
            if depth == 0:
                break
        if i != len(tokens) - 1:
            break
        tokens = tokens[1:-1]
    return tokens


def is_zero(tokens):
    tokens = strip_parens(tokens)
    return (len(tokens) == 1 and tokens[0][1:] == ("OPERAND", "NUMBER")
            and float(tokens[0][0]) == 0)


def formula_tokens(formula):
    from openpyxl.formula import Tokenizer
    from openpyxl.formula.tokenizer import TokenizerError

    try:
        return [(t.value if t.subtype == "TEXT" else t.value.upper(), t.type, t.subtype)
                for t in Tokenizer(formula).items if t.type != "WHITE-SPACE"]
    except TokenizerError:
        return []


def zero_floor_expression(formula):
    tokens = strip_parens(formula_tokens(formula))
    if not tokens or tokens[0][1:] != ("FUNC", "OPEN") or tokens[-1][1:] != ("FUNC", "CLOSE"):
        return None
    depth = 0
    for _, _, subtype in tokens[:-1]:
        depth += (subtype == "OPEN") - (subtype == "CLOSE")
        if depth == 0:
            return None
    args, _ = split_top(tokens[1:-1], {("SEP", ",")})
    func = tokens[0][0]
    if func == "MAX(" and len(args) == 2:
        if is_zero(args[0]) != is_zero(args[1]):
            return "MAX_WITH_ZERO", args[1] if is_zero(args[0]) else args[0]
        return None
    if func != "IF(" or len(args) != 3:
        return None
    condition, yes, no = args
    terms, operators = split_top(strip_parens(condition), {("OPERATOR-INFIX", x) for x in ("<", ">", "<=", ">=")})
    if len(operators) != 1:
        return None
    left, right = terms
    op = operators[0]
    if is_zero(left):
        left, right = right, left
        op = {"<": ">", ">": "<", "<=": ">=", ">=": "<="}[op]
    if not is_zero(right) or is_zero(left):
        return None
    zero_branch, value_branch = (yes, no) if op.startswith("<") else (no, yes)
    if is_zero(zero_branch) and strip_parens(left) == strip_parens(value_branch):
        return "IF_NEGATIVE_TO_ZERO", value_branch
    return None


def zero_floor_pattern(formula):
    match = zero_floor_expression(formula)
    return match[0] if match else None


def numeric(value):
    return type(value) in (int, float) and math.isfinite(value)


def evaluate_arithmetic(tokens, read):
    """Evaluate the supported scalar arithmetic subset without executing Excel formulas."""
    if not tokens or len(tokens) > 128:
        raise ValueError("Expresión ausente o fuera del límite de 128 elementos.")
    index = 0

    def consume():
        nonlocal index
        if index == len(tokens):
            raise ValueError("Expresión aritmética incompleta.")
        token = tokens[index]
        index += 1
        return token

    def factor():
        value, kind, subtype = consume()
        if kind == "OPERATOR-PREFIX" and value in {"+", "-"}:
            operand = factor()
            return operand if value == "+" else -operand
        if (value, kind, subtype) == ("(", "PAREN", "OPEN"):
            operand = expression(0)
            if consume() != (")", "PAREN", "CLOSE"):
                raise ValueError("Paréntesis aritméticos incompatibles.")
            return operand
        if (kind, subtype) == ("OPERAND", "NUMBER"):
            operand = float(value)
            if not numeric(operand):
                raise ValueError("Literal numérico no finito.")
            return operand
        if (kind, subtype) == ("OPERAND", "RANGE") and re.fullmatch(r"\$?[A-Z]{1,3}\$?[1-9][0-9]*", value):
            return read(value.replace("$", ""))
        raise ValueError(f"Operando fuera del subconjunto compatible: {value}.")

    operations = {"+": (1, operator.add), "-": (1, operator.sub),
                  "*": (2, operator.mul), "/": (2, operator.truediv)}

    def expression(minimum):
        left = factor()
        while index < len(tokens):
            value, kind, _ = tokens[index]
            if kind != "OPERATOR-INFIX" or value not in operations:
                break
            precedence, operation = operations[value]
            if precedence < minimum:
                break
            consume()
            left = operation(left, expression(precedence+1))
            if not numeric(left):
                raise ValueError("Resultado aritmético intermedio no finito.")
        return left

    result = expression(0)
    if index != len(tokens) or not numeric(result):
        raise ValueError("La expresión aritmética no produce un resultado finito compatible.")
    return result


def zero_floor_impact(cell, formula, cached_sheet, tolerance):
    recorded = cached_sheet[cell].value
    result = {"cell": cell, "cached_result": recorded if numeric(recorded) else None}
    match = zero_floor_expression(formula) if isinstance(formula, str) else None
    if not match:
        return {**result, "status": "no_supported_floor"}
    pattern, tokens = match
    inputs = {}

    def read(coordinate):
        if coordinate not in inputs:
            value = cached_sheet[coordinate].value
            if not numeric(value):
                raise ValueError(f"{coordinate} carece de un valor numérico guardado.")
            inputs[coordinate] = value
        return inputs[coordinate]

    try:
        unclipped = evaluate_arithmetic(tokens, read)
    except (ValueError, ArithmeticError) as exc:
        return {**result, "status": "blocked", "reason": str(exc), "pattern": pattern}
    clipped = max(0, unclipped)
    cache_status = ("unavailable" if result["cached_result"] is None else
                    "matches" if abs(recorded-clipped) <= tolerance else "differs")
    return {**result, "status": "calculated", "pattern": pattern, "formula": formula,
            "inputs": inputs, "unclipped": unclipped, "clipped": clipped,
            "clipped_minus_unclipped": clipped-unclipped, "cache_status": cache_status}


def additive_leakage_term(tokens, baseline, project):
    """Recognize duration times a sum with one positive baseline-minus-project term."""
    ref = lambda cell: [(cell, "OPERAND", "RANGE")]
    normalized = [(v.replace("$", "") if s == "RANGE" else v, k, s) for v, k, s in tokens]
    for cell in (baseline, project):
        if normalized.count(ref(cell)[0]) != 1:
            return None
    factors, ops = split_top(strip_parens(normalized), {("OPERATOR-INFIX", "*")})
    if ops != ["*"]:
        return None
    for sum_factor, duration in (factors, factors[::-1]):
        terms, operators = split_top(strip_parens(sum_factor), {("OPERATOR-INFIX", "+")})
        if operators != ["+"]:
            continue
        for term in terms:
            operands, subtraction = split_top(strip_parens(term), {("OPERATOR-INFIX", "-")})
            if subtraction == ["-"] and list(map(strip_parens, operands)) == [ref(baseline), ref(project)]:
                return duration
    return None


def zero_floor_leakage_impact(cell, formula, cached_sheet, rule):
    baseline, project = (rule[k] for k in ("baseline_leakage_cell", "project_leakage_cell"))
    reconstructed = zero_floor_impact(cell, formula, cached_sheet, rule["absolute_tolerance"])
    result = {**reconstructed, "baseline_leakage_cell": baseline, "project_leakage_cell": project}
    if result["status"] != "calculated":
        return result
    _, tokens = zero_floor_expression(formula)
    duration_tokens = additive_leakage_term(tokens, baseline, project)
    if duration_tokens is None:
        return {**result, "status": "blocked", "reason": "No se verificó un término aditivo de fugas de línea base menos proyecto."}
    inputs = result["inputs"]
    result.update(baseline_leakage=inputs[baseline], project_leakage=inputs[project])
    if inputs[baseline] <= 0 or inputs[project] != 0:
        return {**result, "status": "condition_not_met"}
    try:
        duration = evaluate_arithmetic(duration_tokens, inputs.__getitem__)
        if duration <= 0:
            raise ValueError("El multiplicador del periodo debe ser positivo.")
        without = evaluate_arithmetic(tokens, lambda c: 0 if c == baseline else inputs[c])
        contribution = duration * inputs[baseline]
        if not numeric(contribution):
            raise ValueError("La contribución reconstruida no es finita.")
    except (ValueError, ArithmeticError) as exc:
        return {**result, "status": "blocked", "reason": str(exc)}
    without_clipped = max(0, without)
    return {**result, "status": "calculated", "duration_multiplier": duration,
            "additive_leakage_before_floor": contribution, "without_leakage_unclipped": without,
            "without_leakage_clipped": without_clipped,
            "with_minus_without_leakage": result["clipped"] - without_clipped}


def literal_number(tokens):
    tokens = strip_parens(tokens)
    if len(tokens) == 1 and tokens[0][1:] == ("OPERAND", "NUMBER"):
        return Decimal(tokens[0][0])
    return None


def monthly_factor(formula):
    """Return the literal numerator of a supported whole-expression N/12 factor."""
    arithmetic = {("OPERATOR-INFIX", op) for op in ("+", "-", "*", "/", "^", "&", "=", "<", ">", "<=", ">=", "<>")}

    def fraction(tokens):
        parts, ops = split_top(strip_parens(tokens), arithmetic)
        if ops == ["/"] and literal_number(parts[1]) == 12:
            return literal_number(parts[0])
        return None

    tokens = strip_parens(formula_tokens(formula))
    parts, ops = split_top(tokens, arithmetic)
    if ops == ["*", "/"] and literal_number(parts[2]) == 12:
        return literal_number(parts[1])
    if ops == ["*"]:
        left, right = map(fraction, parts)
        if (left is None) != (right is None):
            return left if left is not None else right
        return None
    return fraction(tokens)


def embedded_literals(formula):
    """Return numeric candidates without interpreting references or quoted text."""
    tokens = formula_tokens(formula)
    if not tokens:
        return None
    numeric_only = all(
        (kind, subtype) == ("OPERAND", "NUMBER") or kind == "PAREN"
        or (kind in {"OPERATOR-INFIX", "OPERATOR-PREFIX", "OPERATOR-POSTFIX"}
            and value in {"+", "-", "*", "/", "^", "%"})
        for value, kind, subtype in tokens
    )
    numbers = {i: Decimal(value) for i, (value, kind, subtype) in enumerate(tokens)
               if (kind, subtype) == ("OPERAND", "NUMBER")}
    months = monthly_factor(formula)
    month_positions = [
        i for i, value in numbers.items()
        if months is not None and value == months and 0 < months <= 12
        and tokens[i+1:i+2] == [("/", "OPERATOR-INFIX", "")]
        and numbers.get(i+2) == 12
    ]
    month_index = month_positions[0] if len(month_positions) == 1 else None
    literals = []
    for i, value in numbers.items():
        if tokens[i+1:i+2] == [("%", "OPERATOR-POSTFIX", "")]:
            literals.append({"kind": "percent", "literal": tokens[i][0] + "%"})
        elif i == month_index:
            literals.append({"kind": "month_fraction", "literal": f"{tokens[i][0]}/{tokens[i+2][0]}"})
        elif month_index is not None and i == month_index+2:
            continue
        elif 0 < value < 1:
            literals.append({"kind": "decimal_fraction", "literal": tokens[i][0]})
        elif value not in {0, 1} or numeric_only:
            literals.append({"kind": "number", "literal": tokens[i][0]})
    return {"numeric_only": numeric_only, "literals": literals}


def inspect(path, rules, issues, issue):
    from openpyxl import load_workbook
    from openpyxl.utils.cell import get_column_letter

    details = []
    with ExitStack() as stack:
        wb = load_workbook(path, read_only=True, data_only=False, keep_links=False)
        stack.callback(wb.close)
        cache = None
        if any(rule["check"] in IMPACT_CHECKS for rule in rules):
            cache = load_workbook(path, read_only=True, data_only=True, keep_links=False)
            stack.callback(cache.close)
        for rule in rules:
            sheet, address, check = rule["sheet"], rule["range"], rule["check"]
            label = f"{path} :: {sheet}!{address}"
            detail = {"sheet": sheet, "range": address, "check": check, "source": rule["source"]}
            details.append(detail)
            if sheet not in wb.sheetnames:
                detail["status"] = "missing_sheet"
                issue(issues, "blocked", "FORMULA_CHECK_NOT_RUN", label, "No existe la hoja configurada.")
                continue
            left, top, right, bottom = rule["bounds"]
            constants, blanks, floors, unsupported = [], [], [], []
            proration, unverified = [], []
            embedded = []
            impacts = []
            formula_count = 0
            rows = iter(wb[sheet].iter_rows(min_row=top, max_row=bottom, min_col=left, max_col=right))
            for row_number in range(top, bottom + 1):
                cells = next(rows, ())
                for col in range(left, right + 1):
                    offset = col - left
                    cell = cells[offset] if offset < len(cells) else None
                    coordinate = f"{get_column_letter(col)}{row_number}"
                    value = cell.value if cell is not None else None
                    if check in IMPACT_CHECKS:
                        formula = value if cell is not None and cell.data_type == "f" else None
                        if check == "zero_floor_impact":
                            impacts.append(zero_floor_impact(coordinate, formula, cache[sheet], rule["absolute_tolerance"]))
                        else:
                            impacts.append(zero_floor_leakage_impact(coordinate, formula, cache[sheet], rule))
                    if check == "monthly_proration":
                        months = (monthly_factor(value) if cell is not None and cell.data_type == "f"
                                  and isinstance(value, str) else None)
                        if months is None:
                            unverified.append(coordinate)
                        else:
                            expected = rule["expected_months"]
                            proration.append({"cell": coordinate, "applied_months": str(months),
                                              "applied_denominator": 12, "expected_months": expected,
                                              "status": "matches" if months == expected else "mismatch"})
                    if cell is not None and cell.data_type == "f":
                        formula_count += 1
                        if check == "embedded_parameters":
                            candidates = embedded_literals(value) if isinstance(value, str) else None
                            if candidates is None:
                                unsupported.append(coordinate)
                            elif candidates["literals"]:
                                embedded.append({"cell": coordinate, "formula": value, **candidates})
                        if check == "zero_floor":
                            if not isinstance(value, str):
                                unsupported.append(coordinate)
                            elif pattern := zero_floor_pattern(value):
                                floors.append({"cell": coordinate, "pattern": pattern})
                    elif check == "expected_formula":
                        (blanks if value is None else constants).append(coordinate)
            detail.update(status="checked", cells_checked=(right-left+1)*(bottom-top+1),
                          formulas=formula_count, constant_cells=constants, blank_cells=blanks,
                          zero_floor_cells=floors, unsupported_formula_cells=unsupported)
            if check == "monthly_proration":
                detail.update(period=rule["period"], expected_months=rule["expected_months"],
                              proration_cells=proration, unverified_cells=unverified)
                for result in proration:
                    if result["status"] == "mismatch":
                        issue(issues, "warning", "FORMULA_PRORATION_MISMATCH", label,
                              f"{result['cell']}: factor aplicado {result['applied_months']}/12; "
                              f"esperado {result['expected_months']}/12 según el periodo documentado. "
                              f"Fuente: {rule['source']}.")
                if unverified:
                    issue(issues, "blocked", "FORMULA_PRORATION_UNVERIFIED", label,
                          f"{len(unverified)} celdas sin factor mensual literal verificable "
                          f"({', '.join(unverified[:10])}).")
            if check == "embedded_parameters":
                detail["embedded_parameter_cells"] = embedded
                if embedded:
                    preview = ", ".join(row["cell"] for row in embedded[:10])
                    issue(issues, "warning", "FORMULA_EMBEDDED_NUMERIC_PARAMETERS", label,
                          f"{len(embedded)} fórmulas con literales numéricos candidatos ({preview}). "
                          f"Fuente: {rule['source']}.")
            if check == "zero_floor_impact":
                detail.update(zero_floor_impacts=impacts, unit=rule["unit"],
                              absolute_tolerance=rule["absolute_tolerance"])
                for impact in impacts:
                    location = f"{path} :: {sheet}!{impact['cell']}"
                    if impact["status"] == "blocked":
                        issue(issues, "blocked", "FORMULA_ZERO_FLOOR_IMPACT_UNVERIFIED", location, impact["reason"])
                    elif impact["status"] == "no_supported_floor":
                        issue(issues, "info", "FORMULA_ZERO_FLOOR_NOT_APPLICABLE", location,
                              "La celda carece de una fórmula de recorte compatible.")
                    else:
                        if impact["clipped_minus_unclipped"] > rule["absolute_tolerance"]:
                            issue(issues, "warning", "FORMULA_ZERO_FLOOR_IMPACT", location,
                                  f"Sin recorte {impact['unclipped']:.6f}; con recorte {impact['clipped']:.6f}; "
                                  f"incremento {impact['clipped_minus_unclipped']:.6f} {rule['unit']}.")
                        if impact["cache_status"] != "matches":
                            issue(issues, "warning", "FORMULA_ZERO_FLOOR_CACHE_UNVERIFIED", location,
                                  "El valor guardado falta o difiere del resultado del recorte reconstruido.")
            if check == "zero_floor_leakage_impact":
                detail.update(zero_floor_leakage_impacts=impacts, unit=rule["unit"],
                              absolute_tolerance=rule["absolute_tolerance"])
                for impact in impacts:
                    location = f"{path} :: {sheet}!{impact['cell']}"
                    if impact["status"] in {"blocked", "no_supported_floor"}:
                        issue(issues, "blocked", "FORMULA_LEAKAGE_IMPACT_UNVERIFIED", location,
                              impact.get("reason", "La celda carece de una fórmula de recorte compatible."))
                    elif impact["status"] == "calculated":
                        increase = impact["with_minus_without_leakage"]
                        if increase > rule["absolute_tolerance"]:
                            issue(issues, "warning", "FORMULA_BASELINE_LEAKAGE_INCREASES_REDUCTIONS", location,
                                  f"Fugas del proyecto cero. Con el término {impact['clipped']:.6f}; "
                                  f"sin el término {impact['without_leakage_clipped']:.6f}; "
                                  f"incremento {increase:.6f} {rule['unit']}.")
                        if impact["cache_status"] != "matches":
                            issue(issues, "warning", "FORMULA_ZERO_FLOOR_CACHE_UNVERIFIED", location,
                                  "El valor guardado falta o difiere del resultado con fugas reconstruido.")
            for code, cells, description in [
                ("EXPECTED_FORMULA_CONSTANT", constants, "Constantes donde se esperaban fórmulas"),
                ("EXPECTED_FORMULA_BLANK", blanks, "Celdas vacías donde se esperaban fórmulas"),
                ("FORMULA_NEGATIVES_CLIPPED_TO_ZERO", [entry["cell"] for entry in floors],
                 "Fórmulas que pueden truncar resultados negativos a cero"),
                ("FORMULA_PATTERN_NOT_CHECKED", unsupported, "Fórmulas de tipo no compatible"),
            ]:
                if cells:
                    preview = ", ".join(cells[:10]) + ("…" if len(cells) > 10 else "")
                    severity = "blocked" if code == "FORMULA_PATTERN_NOT_CHECKED" else "warning"
                    issue(issues, severity, code, label,
                          f"{description}: {len(cells)} ({preview}). Fuente: {rule['source']}.")
    return details

