"""Reconcile model block labels and initial-period calculation with documented dates."""
import json
from datetime import date, datetime
from pathlib import Path

if __package__:
    from .class_area_checks import checked_cells
    from .formula_checks import documented_months, formula_tokens, monthly_factor, numeric, strip_parens
else:
    from class_area_checks import checked_cells
    from formula_checks import documented_months, formula_tokens, monthly_factor, numeric, strip_parens


def load_rules(filename):
    if not filename:
        return {}
    manifest = Path(filename).expanduser().resolve()
    data = json.loads(manifest.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or data.get("schema_version") != 1 or not isinstance(data.get("checks"), list):
        raise ValueError("El control de periodos requiere schema_version=1 y una lista checks.")
    rules = {}
    for rule in data["checks"]:
        book = (manifest.parent / rule["workbook"]).resolve()
        if (book.suffix.lower() not in {".xlsx", ".xlsm"} or not rule["sheet"].strip()
                or not rule["source"].strip()):
            raise ValueError("Indica un libro Excel, una hoja y la fuente del periodo.")
        period = rule["monitoring_period"]
        start, end = (date.fromisoformat(period[k]) for k in ("start", "end"))
        if start >= end:
            raise ValueError("El periodo de monitoreo requiere fecha inicial anterior a la final.")
        blocks = rule["blocks"]
        if not isinstance(blocks, list) or not blocks or any(not b["label"].strip() for b in blocks):
            raise ValueError("Configura al menos un bloque de periodo con etiqueta.")
        fields = ("start_cell", "end_cell", "result_cell")
        normalized = []
        for block in blocks:
            cells = checked_cells([block[k] for k in fields])
            normalized.append({**block, **dict(zip(fields, cells))})
        first = rule.get("first_baseline")
        if first is not None:
            first_end = date.fromisoformat(first["partial_end"])
            months = documented_months({"start": start.isoformat(), "end": first_end.isoformat()})
            if first_end > end or months >= 12 or not first["source_sheet"].strip():
                raise ValueError("Configura un primer tramo parcial dentro del periodo y su hoja de origen.")
            cell, source_cell = checked_cells([first["cell"]])[0], checked_cells([first["source_cell"]])[0]
            first = {**first, "cell": cell, "source_cell": source_cell, "expected_months": months}
        rules.setdefault(book, []).append({**rule, "blocks": normalized, "first_baseline": first,
                                           "monitoring_period": {"start": start.isoformat(), "end": end.isoformat()}})
    return rules


def endpoint(value):
    if isinstance(value, datetime):
        value = value.date()
    if isinstance(value, date):
        return "date", value
    if type(value) is int and 1900 <= value <= 9999:
        return "year", value
    if isinstance(value, str):
        try:
            return "date", date.fromisoformat(value)
        except ValueError:
            if len(value) == 4 and value.isascii() and value.isdigit() and 1900 <= int(value) <= 9999:
                return "year", int(value)
    return None, None


def compare_block(block, ws, cached, start, end, issues, issue, label):
    result = {**block}
    a_kind, a = endpoint(cached[block["start_cell"]].value)
    b_kind, b = endpoint(cached[block["end_cell"]].value)
    location = f"{label} :: {block['label']}"
    if a_kind is None or a_kind != b_kind or a >= b:
        result["period_status"] = "blocked"
        issue(issues, "blocked", "MONITORING_BLOCK_DATES_UNVERIFIED", location,
              "Los extremos carecen de fechas o años comparables y ordenados.")
    elif a_kind == "year":
        result.update(period_status="year_labels_only", start_label=a, end_label=b, label_span_years=b-a)
        issue(issues, "info", "MONITORING_BLOCK_YEAR_LABELS_ONLY", location,
              f"{a}-{b}: los rótulos anuales carecen de precisión para comprobar las fechas exactas.")
        if a < start.year or b > end.year:
            result["label_outside_monitoring_years"] = True
            issue(issues, "warning", "MONITORING_BLOCK_YEAR_LABEL_OUTSIDE", location,
                  f"Los rótulos {a}-{b} se salen del intervalo de años {start.year}-{end.year}. "
                  "Comprueba la convención de inicio y cierre.")
    else:
        outside = a < start or b > end
        result.update(period_status="outside" if outside else "within",
                      start_date=a.isoformat(), end_date=b.isoformat())
        if outside:
            issue(issues, "warning", "MONITORING_BLOCK_DATES_OUTSIDE", location,
                  f"Fechas de la hoja {a}-{b} fuera del intervalo documentado {start} a {end}.")
    target = ws[block["result_cell"]]
    stored = cached[block["result_cell"]].value
    result["result_value"] = stored if numeric(stored) else None
    result["result_kind"] = ("formula" if target.data_type == "f" else
                             "fixed_zero" if numeric(target.value) and target.value == 0 else "other")
    if result["result_kind"] == "fixed_zero":
        issue(issues, "warning", "MONITORING_BLOCK_FIXED_ZERO", f"{location} :: {block['result_cell']}",
              "El resultado del bloque contiene un cero fijo.")
    return result


def reference_target(token):
    if token[1:] != ("OPERAND", "RANGE") or "!" not in token[0]:
        return None
    sheet, cell = token[0].rsplit("!", 1)
    if sheet.startswith("'") and sheet.endswith("'"):
        sheet = sheet[1:-1].replace("''", "'")
    return sheet.casefold(), cell.replace("$", "")


def compare_first(first, ws, cache, issues, issue, label):
    cell, source_sheet, source_cell = (first[k] for k in ("cell", "source_sheet", "source_cell"))
    detail = {**first}
    location = f"{label} :: {cell}"
    if source_sheet not in cache.sheetnames:
        detail["status"] = "blocked"
    else:
        value = ws[cell].value
        formula = value if ws[cell].data_type == "f" and isinstance(value, str) else None
        source = cache[source_sheet][source_cell].value
        observed = cache[ws.title][cell].value
        tokens = strip_parens(formula_tokens(formula)) if formula else []
        if tokens[:1] == [("+", "OPERATOR-PREFIX", "")]:
            tokens = strip_parens(tokens[1:])
        target = (source_sheet.casefold(), source_cell)
        references = [t for t in map(reference_target, tokens) if t is not None]
        detail.update(formula=formula, source_value=source if numeric(source) else None,
                      applied_value=observed if numeric(observed) else None)
        if (len(tokens) == 1 and reference_target(tokens[0]) == target and numeric(source)
                and numeric(observed) and source == observed):
            detail.update(status="full_year_direct_reference", applied_months=12)
            issue(issues, "warning", "MONITORING_FIRST_BASELINE_NOT_PRORATED", location,
                  f"Referencia directa a {source_sheet}!{source_cell} con su importe íntegro; "
                  f"el primer tramo documentado abarca {first['expected_months']} meses.")
            return detail
        applied = monthly_factor(formula) if formula and references == [target] else None
        if applied is not None:
            match = applied == first["expected_months"]
            detail.update(status="proration_matches" if match else "proration_differs", applied_months=str(applied))
            if not match:
                issue(issues, "warning", "MONITORING_FIRST_BASELINE_PRORATION_MISMATCH", location,
                      f"Factor literal {applied}/12 frente a {first['expected_months']}/12 esperado.")
            return detail
        detail["status"] = "blocked"
    issue(issues, "blocked", "MONITORING_FIRST_BASELINE_UNVERIFIED", location,
          "No se pudo verificar la fórmula, la referencia o su valor guardado.")
    return detail


def inspect(path, rules, issues, issue):
    from contextlib import ExitStack
    from openpyxl import load_workbook

    results = []
    with ExitStack() as stack:
        books = []
        for cached in (False, True):
            stream = stack.enter_context(path.open("rb"))
            wb = load_workbook(stream, read_only=True, data_only=cached, keep_links=False)
            stack.callback(wb.close)
            books.append(wb)
        formulas, cache = books
        for rule in rules:
            sheet = rule["sheet"]
            label = f"{path} :: {sheet}"
            period = rule["monitoring_period"]
            detail = {"sheet": sheet, "monitoring_period": period, "source": rule["source"]}
            results.append(detail)
            if sheet not in formulas.sheetnames:
                detail["status"] = "blocked"
                issue(issues, "blocked", "MONITORING_PERIOD_CHECK_NOT_RUN", label, "No existe la hoja configurada.")
                continue
            start, end = (date.fromisoformat(period[k]) for k in ("start", "end"))
            detail.update(status="checked", blocks=[
                compare_block(block, formulas[sheet], cache[sheet], start, end, issues, issue, label)
                for block in rule["blocks"]
            ])
            if rule["first_baseline"] is not None:
                detail["first_baseline"] = compare_first(rule["first_baseline"], formulas[sheet], cache,
                                                         issues, issue, label)
    return results

