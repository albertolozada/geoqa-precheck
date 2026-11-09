# Tasas anuales repetidas e inventario cartográfico

Configura una regla por dominio. Incluye al menos dos años completos comparables, con una celda de tasa en hectáreas por año para cada año. En el inventario declara los archivos del ámbito revisado y clasifica el contenido con evidencia. Resuelve rutas relativas desde el manifiesto.

```json
{
  "schema_version": 1,
  "checks": [{
    "workbook": "ToolC.xlsx",
    "sheet": "Mon_Def",
    "domain": "Área del proyecto",
    "unit": "ha/year",
    "source": "Informe de monitoreo, sección y versión de las tasas",
    "rates": [{"year": 2024, "cell": "G24"}, {"year": 2025, "cell": "K24"}],
    "inventory_source": "Anexo SIG, versión e inventario del dominio",
    "inventory": [
      {"year": 2025, "kind": "coverage_snapshot", "path": "cobertura_bosque_ejemplo.shp"}
    ]
  }]
}
```

```powershell
python -B scripts/precheck.py "RUTA_TOOLC.xlsx" --out "RUTA_NUEVA" --annual-rate-checks "RUTA_MANIFIESTO.json" --hash-inputs
```

- `coverage_snapshot` identifica cobertura a una fecha. `annual_loss` identifica evidencia inventariada de pérdida asignable a un año concreto. Una cobertura de fin de periodo o una transición acumulada se clasifica como cobertura si carece de atribución anual.
- El motor coteja la existencia de las rutas y usa la clasificación aportada por el revisor. La fecha y el dominio de cada capa, la cobertura del inventario y la validez de la evidencia requieren verificación aparte. Si el inventario está incompleto, delimita explícitamente el ámbito en `inventory_source`.
- El motor agrupa valores numéricos almacenados o cacheados exactamente iguales. Si al menos un año del grupo carece de pérdida anual listada, emite `REPEATED_ANNUAL_RATE_WITHOUT_CARTOGRAPHIC_SUPPORT`. Una tasa repetida con evidencia anual listada queda registrada en el JSON para contraste posterior. Las diferencias que solo desaparecen por redondeo quedan fuera del control.
- Una hoja o ruta inventariada ausente, o una tasa sin valor numérico válido, bloquea la regla. La ausencia del inventario se interpreta dentro de su ámbito, y el listado de una capa anual no demuestra que su superficie reproduzca la tasa.

El JSON conserva `annual_rate_checks` por libro, con el resultado por celda, el estado de la evidencia por año y los grupos repetidos. Este control se puede ejecutar junto con `--class-area-checks` para separar el contraste de tasas anuales del contraste de pérdidas acumuladas.
