# Parámetros documentados y usos en Excel

Transcribe el valor, la unidad y el periodo atribuible al parámetro desde la fuente revisada. Usa `null` si el periodo del valor no está documentado. Conserva la sección y página en `source`. Una frecuencia de medición o el periodo general del informe pueden anotarse como contexto. Asígnalos al parámetro solo cuando la fuente vincule el valor a ese intervalo.

```json
{
  "schema_version": 1,
  "checks": [{
    "workbook": "ToolC.xlsx",
    "absolute_tolerance": 0.01,
    "documented": {
      "id": "A-1.2",
      "value": 45.88,
      "unit": "ha",
      "period": null,
      "source": "MR §15.2.2, página PDF 86"
    },
    "targets": [{
      "sheet": "Mon_Def",
      "cell": "G25",
      "unit": "ha/year",
      "period": {"start": "2024-01-01", "end": "2024-12-31"},
      "source": "ToolC del MR, bloque de 2024; MR §16.3"
    }]
  }]
}
```

```powershell
python -B scripts/precheck.py "RUTA_TOOLC.xlsx" --out "RUTA_NUEVA" --parameter-checks "RUTA_MANIFIESTO.json" --hash-inputs
```

Usa `ha`, `m2`, `ha/year` o `m2/year`. El control normaliza la escala de superficie y compara la base de unidad (área o tasa anual) y las fechas exactas del periodo. Solo compara magnitudes como equivalentes cuando coinciden la base y el periodo. Si la base difiere o falta un periodo, el delta es **nominal**. El programa no anualiza superficies ni reconstruye tasas.

La tolerancia se aplica tras normalizar la escala a hectáreas o hectáreas por año, según la base. Cuando la base o el periodo no son comparables, se usa únicamente para señalar una diferencia entre los números. Un delta nominal de cero puede coexistir con discrepancias de unidad o periodo. Los códigos `PARAMETER_UNIT_BASIS_MISMATCH`, `PARAMETER_PERIOD_NOT_DOCUMENTED`, `PARAMETER_PERIOD_MISMATCH` y los códigos de diferencia numérica se informan por separado.

GeoQA lee la celda almacenada o cacheada sin recalcular el libro. El revisor verifica la transcripción del informe y las unidades y fechas de cada uso. Las rutas relativas parten del manifiesto y el resultado por celda aparece en `details.parameter_checks` del JSON.
