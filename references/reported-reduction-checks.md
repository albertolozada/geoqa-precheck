# Reducciones declaradas en PDF y anexos Excel

Incluye los dos libros entre las entradas. Configura la página PDF (desde 1), el anexo de cada libro y las celdas candidatas. Las rutas relativas parten del manifiesto. El PDF se lee con PyMuPDF y queda vinculado por SHA-256 en el resultado.

```json
{
  "schema_version": 1,
  "checks": [{
    "source": "MR, Tabla 6",
    "report": {"path": "MR.pdf", "page": 42},
    "books": [
      {
        "path": "PD/ToolC.xlsx",
        "annex": "Annex B02",
        "sheet": "Mon_Def",
        "candidates": [{"result_cell": "D62", "baseline_cell": "C57", "observed_cell": "D57",
                        "start_cell": "G9", "end_cell": "G10"}]
      },
      {
        "path": "MR/ToolC.xlsx",
        "annex": "Annex A.1",
        "sheet": "Mon_Def",
        "candidates": [{"result_cell": "D62", "baseline_cell": "C57", "observed_cell": "D57",
                        "start_cell": "G9", "end_cell": "G10"}]
      }
    ]
  }]
}
```

```powershell
python -B scripts/precheck.py "PD/ToolC.xlsx" "MR/ToolC.xlsx" --out "RUTA_NUEVA" --reported-reduction-checks "RUTA_MANIFIESTO.json" --hash-inputs
```

La extracción reconoce una frase del tipo `reducing deforestation by 123 hectares during the 2023–2024 period and by 128 hectares during the 2024–2025 period (Annex A.1)`. Un formato distinto o varias coincidencias bloquean el cotejo. GeoQA coteja los importes en hectáreas al nivel de redondeo declarado en la frase. El resultado distingue importes guardados en la celda de salida de aquellos que se pueden reproducir al restar los dos operandos configurados.

El contraste de periodos usa los años de ambos extremos, conservando la fecha completa del libro si existe. Una coincidencia de años no establece fechas exactas. Las alertas señalan valores ausentes en las **celdas configuradas** del anexo citado o importes guardados que coinciden con los números declarados y difieren en periodo. El detalle `reported_reduction_checks` conserva referencias, operandos, fórmulas y coincidencias. La correspondencia aritmética no establece la procedencia histórica del texto ni demuestra una reducción observada.
