# Contabilización del carbono orgánico del suelo

Usa `--soc-checks` con un manifiesto JSON que contenga `schema_version: 1` y una lista `checks`. Cada regla incluye `workbook`, `check`, `label`, `source` y `absolute_tolerance`. Usa referencias de la forma `{"sheet":"Mon_Def","cell":"K27"}`. Las rutas relativas del libro se resuelven desde el manifiesto.

```json
{
  "schema_version": 1,
  "checks": [{
    "workbook": "ToolC.xlsx",
    "check": "annual_cos",
    "label": "Escenario monitoreado, proyecto, 2025",
    "source": "MR y hoja de cálculo de emisiones de proyecto",
    "absolute_tolerance": 0.01,
    "areas": [
      {"sheet": "Mon_Def", "cell": "C24"},
      {"sheet": "Mon_Def", "cell": "G24"},
      {"sheet": "Mon_Def", "cell": "K24"}
    ],
    "factor": {"sheet": "Mon_Def", "cell": "K18"},
    "applied": {"sheet": "Mon_Def", "cell": "K27"}
  }]
}
```

```powershell
python -B scripts/precheck.py "RUTA_TOOLC.xlsx" --out "RUTA_NUEVA" --soc-checks "RUTA_MANIFIESTO.json" --hash-inputs
```

- `annual_cos`: suma las superficies `areas` en ha y multiplica por `factor` en tCO₂e/ha/año. Coteja el resultado anual con `applied` en tCO₂e. El cero aplicado con reconstrucción positiva genera una alerta específica.
- `initial_cohort`: configura `baseline_area` y `carried_area` en ha, `baseline_proration` con la fórmula literal de la emisión inicial y `monitored_area` en ha como contexto. Advierte si la cohorte arrastrada coincide con la superficie íntegra y supera el contrafactual que aplicaría el mismo factor parcial. La tolerancia de esta regla está en ha.
- `reported_equation`: transcribe `reported_tco2e` de la ecuación documentada y configura la celda `modeled_total` en tCO₂e del año comparable. La tolerancia está en tCO₂e.

Indica una regla por año, dominio y escenario. Verifica que las cohortes sean las aplicables y que las magnitudes representen las mismas unidades y el mismo año. El programa lee fórmulas y sus valores guardados, y deja bloqueada la regla cuando falta un valor numérico. El JSON registra los cálculos y referencias bajo `details.soc_checks`. La reconstrucción es aritmética con los insumos configurados. La procedencia real del factor, su unidad normativa y la justificación de las cohortes requieren revisión documental.

## Fuente y unidad del SOCeq

Añade una regla `factor_metadata` a `checks`. Se requiere PyMuPDF para leer el PDF y OpenPyXL para leer ToolC. La ruta del PDF se resuelve desde el manifiesto y se lee únicamente para esta regla. Las páginas se cuentan desde 1.

```json
{
  "workbook": "ToolC.xlsx",
  "check": "factor_metadata",
  "label": "SOCeq de bosque",
  "source": "MR §15.2.1 y ToolC del MR",
  "absolute_tolerance": 0.01,
  "report": {
    "path": "MR.pdf",
    "page": 83,
    "heading": "Soil Organic Carbon Emission Factor, SOCeq in Forest",
    "duration_page": 115,
    "duration_heading": "Carbon dioxide equivalent from soil organic carbon (SOC)"
  },
  "stock": {"sheet": "LB_Def_Bos", "cell": "H7"},
  "stock_metadata": {"sheet": "LB_Def_Bos", "cell": "I7"},
  "conversion": {"sheet": "LB_Def_Bos", "cell": "C14"},
  "factor": {"sheet": "LB_Def_Bos", "cell": "C16"}
}
```

La regla admite fichas de texto con las etiquetas de la plantilla del piloto (`Data unit`, `Source of data used` y `Value (s)`) y un horizonte descrito como `over N years` bajo el encabezado configurado. En ToolC, exige una anotación del stock en tC/ha seguida de la fuente. Admite la abreviatura `tC ha` de la hoja probada. Verifica la forma `(stock / años) * conversión`, la fórmula `44/12` y sus valores guardados. Las celdas deben estar en la misma hoja.

El contraste separa la fuente declarada, la unidad del campo de unidad, la unidad del valor aplicado y el valor numérico. Compara los textos de fuente tras normalizar mayúsculas, espacios y puntuación final. Una diferencia textual indica que las referencias necesitan conciliación. Los PDF escaneados, formatos no reconocidos, horizontes ambiguos y fórmulas fuera del patrón quedan sin verificar. El JSON registra la huella del PDF, las páginas, los campos extraídos y las referencias de ToolC.
