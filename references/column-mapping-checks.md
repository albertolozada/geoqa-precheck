# Cotejo de columnas de línea base y proyecto

Configura el encabezado real de cada columna, las filas de cálculo que representan cada rol, la unidad común y la tolerancia. El cotejo alinea las filas de la tabla con las columnas del modelo desde `first_column` y exige que el año coincida en cada par y sea único.

```json
{
  "schema_version": 1,
  "checks": [{
    "workbook": "ToolC.xlsx",
    "source": "Tabla de fugas y referencias documentadas al modelo",
    "unit": "tCO2e",
    "absolute_tolerance": 0.01,
    "table": {
      "sheet": "Tabla PD REDD+",
      "header_row": 1,
      "first_row": 2,
      "last_row": 42,
      "year_column": "A",
      "baseline_column": "D",
      "project_column": "E",
      "baseline_header": "GHG emissions attributable to leakage in the baseline scenario from deforestation (tCO₂e)",
      "project_header": "GHG emissions attributable to leakage in the Project scenario from deforestation (tCO₂e)"
    },
    "model": {"sheet": "LB_Def_Bos", "first_column": "G", "year_row": 20,
              "baseline_row": 31, "project_row": 34}
  }]
}
```

```powershell
python -B scripts/precheck.py "RUTA_TOOLC.xlsx" --out "RUTA_NUEVA" --column-mapping-checks "RUTA_MANIFIESTO.json"
```

- Un periodo queda `inverted` cuando solo coincide la comparación cruzada. Si coinciden las dos orientaciones, se registra como `ambiguous`. Si ninguna coincide, se registra como `different`. Un valor numérico ausente queda `unavailable`.
- El control emite `SCENARIO_COLUMNS_INVERTED` cuando todos los periodos comprobados son invertidos o ambiguos, con al menos una inversión inequívoca y sin periodos no disponibles. Si solo parte de los periodos muestra inversión y los demás estados impiden atribuirla a toda la tabla, emite `SCENARIO_ROWS_INVERTED`.
- Los encabezados incompatibles y los años desalineados bloquean la regla. El revisor confirma los roles de las filas del modelo, la unidad común y los tramos parciales. La coincidencia del año no demuestra que coincidan las fechas exactas.

El resultado conserva las referencias y valores por periodo en `details.column_mapping_checks` del JSON. GeoQA usa valores almacenados o cacheados y no recalcula Excel. Una coincidencia cruzada comprueba la asignación numérica frente al modelo configurado. La causa del cruce requiere evidencia aparte.
