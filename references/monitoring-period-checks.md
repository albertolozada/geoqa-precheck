# Bloques de monitoreo, prorrateo inicial y ceros fijos

Incluye el libro entre las entradas. Configura las fechas documentadas, las celdas de cada bloque y, cuando corresponda, el primer tramo parcial. La ruta del libro se resuelve desde el manifiesto.

```json
{
  "schema_version": 1,
  "checks": [{
    "workbook": "ToolC.xlsx",
    "sheet": "Mon_Def",
    "source": "MR y hoja de cálculo de monitoreo",
    "monitoring_period": {"start": "2023-05-31", "end": "2025-12-31"},
    "blocks": [
      {"label": "Periodo 1 Manglar", "start_cell": "O9", "end_cell": "O10", "result_cell": "O32"}
    ],
    "first_baseline": {
      "cell": "O20", "source_sheet": "LB_Def_Man", "source_cell": "G26", "partial_end": "2023-12-31"
    }
  }]
}
```

```powershell
python -B scripts/precheck.py "RUTA_TOOLC.xlsx" --out "RUTA_NUEVA" --monitoring-period-checks "RUTA_MANIFIESTO.json"
```

- Las fechas completas se contrastan con los límites documentados. Los años sin mes ni día se tratan como rótulos. Un año fuera del intervalo genera un aviso, sin inferir si el límite es inclusivo o exclusivo.
- Para `first_baseline`, configura una fuente de año completo y el final del tramo inicial. GeoQA cuenta los meses completos por aniversario. Una referencia directa al valor anual, con igualdad de los valores guardados, señala falta de prorrateo. Si la fórmula contiene un factor mensual literal compatible y la referencia esperada, compara el factor con el número de meses. Las fórmulas fuera del patrón quedan sin verificar.
- El resultado numérico fijo cero genera un aviso independiente. Un cero producido por fórmula se identifica como fórmula.

El control usa los valores almacenados y cacheados sin recalcular Excel. El resultado por bloque y celda aparece en `details.monitoring_period_checks`. El manifiesto debe reflejar las fechas de la fuente y la interpretación del tramo parcial.
