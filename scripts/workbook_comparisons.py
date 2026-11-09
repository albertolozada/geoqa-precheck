"""Read-only cell-level differences between explicitly paired Excel workbooks."""
from collections import Counter
from datetime import date, datetime, time, timedelta
from itertools import zip_longest
import json
from pathlib import Path
from zipfile import BadZipFile


def load_rules(filename):
    if not filename:
        return []
    manifest = Path(filename).expanduser().resolve()
    data = json.loads(manifest.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or data.get("schema_version") != 1 or not isinstance(data.get("checks"), list):
        raise ValueError("La comparación de libros requiere schema_version=1 y una lista checks.")
    rules = []
    for row in data["checks"]:
        before, after = ((manifest.parent / row[key]).resolve() for key in ("before", "after"))
        if (before == after or any(p.suffix.lower() not in {".xlsx", ".xlsm"} for p in (before, after))
                or not row["label"].strip() or not row["source"].strip()):
            raise ValueError("Configura dos libros distintos, una etiqueta y una fuente.")
        rules.append({**row, "before": before, "after": after})
    return rules


BLANK = {"kind": "blank", "value": None}
MAX_ROWS = 10000
MAX_COLUMNS = 1024
MAX_CHANGED_CELLS = 100000


def snapshot(cell):
    if cell is None or cell.value is None:
        return BLANK
    value = cell.value
    if cell.data_type == "f":
        if isinstance(value, str):
            return {"kind": "formula", "value": value}
        if type(value).__name__ in {"ArrayFormula", "DataTableFormula"}:
            return {"kind": "formula", "value": {"type": type(value).__name__, **vars(value)}}
        raise ValueError("Tipo de fórmula no compatible.")
    if isinstance(value, (datetime, date, time)):
        return {"kind": type(value).__name__, "value": value.isoformat()}
    if isinstance(value, timedelta):
        return {"kind": "duration", "value": [value.days, value.seconds, value.microseconds]}
    kinds = {"b": "boolean", "n": "number", "e": "error", "s": "text", "inlineStr": "text", "str": "text"}
    if cell.data_type not in kinds or not isinstance(value, (bool, int, float, str)):
        raise ValueError(f"Tipo de dato de celda no compatible: {cell.data_type}.")
    return {"kind": kinds[cell.data_type], "value": value}


def rows(book, sheet):
    if sheet not in book.sheetnames:
        return iter(())
    ws = book[sheet]
    # Some writers leave stale dimensions; inspect the records rather than trusting the declared range.
    ws.reset_dimensions()
    return ws.iter_rows()


def sheet_changes(books, sheet, remaining):
    from openpyxl.utils.cell import get_column_letter

    changes = []
    for row, grid in enumerate(zip_longest(*(rows(b, sheet) for b in books), fillvalue=()), 1):
        if row > MAX_ROWS or max(map(len, grid)) > MAX_COLUMNS:
            raise ValueError(f"{sheet}: se excedió el límite de {MAX_ROWS} filas o {MAX_COLUMNS} columnas.")
        for col, cells in enumerate(zip_longest(*grid), 1):
            before, after, cached_before, cached_after = map(snapshot, cells)
            structural = before != after
            has_formula = "formula" in (before["kind"], after["kind"])
            cache_changed = has_formula and cached_before != cached_after
            if not structural and not cache_changed:
                continue
            if len(changes) >= remaining:
                raise ValueError("Se excedió el límite de celdas cambiadas que admite el informe.")
            if not structural:
                kind = "cached_result_changed"
            elif before["kind"] == after["kind"] == "formula":
                kind = "formula_changed"
            elif after["kind"] == "formula":
                kind = "formula_added" if before["kind"] == "blank" else "value_to_formula"
            elif before["kind"] == "formula":
                kind = "formula_removed" if after["kind"] == "blank" else "formula_to_value"
            elif before["kind"] == "blank":
                kind = "value_added"
            elif after["kind"] == "blank":
                kind = "value_removed"
            else:
                kind = "value_changed"
            change = {"cell": f"{get_column_letter(col)}{row}", "kind": kind, "before": before, "after": after}
            if has_formula:
                change.update(cached_before=cached_before, cached_after=cached_after, cache_changed=cache_changed)
            changes.append(change)
    return changes


def inspect_pair(before, after):
    from contextlib import ExitStack
    from openpyxl import load_workbook

    with ExitStack() as stack:
        books = []
        for cached in (False, True):
            for path in (before, after):
                stream = stack.enter_context(path.open("rb"))
                book = load_workbook(stream, read_only=True, data_only=cached, keep_links=False)
                stack.callback(book.close)
                books.append(book)
        left, right = (b.sheetnames for b in books[:2])
        sheets = []
        counts = Counter()
        remaining = MAX_CHANGED_CELLS
        for sheet in dict.fromkeys([*left, *right]):
            changes = sheet_changes(books, sheet, remaining)
            remaining -= len(changes)
            by_kind = Counter(c["kind"] for c in changes)
            counts.update(by_kind)
            state = "both" if sheet in left and sheet in right else ("added" if sheet in right else "removed")
            sheets.append({"sheet": sheet, "presence": state, "changes": changes,
                           "changed_cells": len(changes), "by_kind": dict(by_kind)})
    return {"sheets": sheets, "sheet_order_changed": left != right, "changed_cells": sum(counts.values()),
            "content_changes": sum(v for k, v in counts.items() if k != "cached_result_changed"),
            "cache_only_changes": counts["cached_result_changed"], "by_kind": dict(counts)}


def compare(rules, input_paths, file_metadata, issues, issue):
    results = []
    for rule in rules:
        before, after = rule["before"], rule["after"]
        label = rule["label"]
        detail = {**rule, "before": str(before), "after": str(after),
                  "same_filename": before.name.casefold() == after.name.casefold()}
        results.append(detail)
        try:
            if before not in input_paths or after not in input_paths:
                raise ValueError("Los dos libros deben figurar entre las entradas.")
            metadata = [file_metadata(p, True) for p in (before, after)]
            diff = inspect_pair(before, after)
            if any(file_metadata(p, True)["sha256"] != m["sha256"] for p, m in zip((before, after), metadata)):
                raise ValueError("Un libro cambió durante la lectura.")
        except (OSError, ValueError, BadZipFile) as exc:
            detail.update(status="blocked", reason=str(exc))
            issue(issues, "blocked", "WORKBOOK_COMPARISON_NOT_RUN", label, str(exc))
            continue
        different_hash = metadata[0]["sha256"] != metadata[1]["sha256"]
        detail.update(diff, status="compared", before_metadata=metadata[0],
                      after_metadata=metadata[1], different_sha256=different_hash)
        if different_hash and detail["same_filename"]:
            issue(issues, "warning", "SAME_NAME_WORKBOOKS_DIFFER", label,
                  f"Libros del mismo nombre con SHA-256 distintos. Celdas con cambio de contenido: "
                  f"{diff['content_changes']}; celdas que solo cambian en caché: {diff['cache_only_changes']}. "
                  f"Fuente: {rule['source']}.")
        for sheet in diff["sheets"]:
            if sheet["changed_cells"] or sheet["presence"] != "both":
                issue(issues, "info", "WORKBOOK_SHEET_DIFF", f"{label} :: {sheet['sheet']}",
                      f"Celdas cambiadas: {sheet['changed_cells']}. Presencia: {sheet['presence']}.")
    return results

