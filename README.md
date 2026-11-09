# GeoQA Precheck — v0.1.21

Extensión de QA/QC preliminar para datos geoespaciales y tabulares. Se instala por separado y **no modifica** `afolu-audit-reviewer`, QGIS ni los datos de los proyectos.

## Compatibilidad

Python 3.10+; para datos SIG: geopandas, fiona, shapely, pyproj, rasterio; para Excel: openpyxl. CSV usa la biblioteca estándar. Las pruebas se ejecutaron con Python 3.12. No se deben actualizar bibliotecas críticas de QGIS para instalar esta skill sin evaluación específica.

## Ejemplos (PowerShell)

```powershell
python scripts\precheck.py "E:\PROYECTO\GIS" --out "C:\QA\geoqa\revision_01"
python scripts\precheck.py "E:\PROYECTO\capa.gpkg" --manifest "references\area_manifest.example.json" --out "C:\QA\geoqa\revision_02"
python -m unittest discover -s tests -v
```

## Resultados

- `report.json`: estructura íntegra de archivos, métricas, comparaciones y incidencias.
- `report.md`: resumen de lectura humana con limitaciones.
- `issues.csv`: registro de alertas para QA/QC o paneles de seguimiento.

## Opciones relevantes

- `--max-features` (20 000): máximo de entidades por capa. Cuando se supera, el área no representa el total y se bloquea la comparación.
- `--max-rows` (3 000): máximo de filas por hoja/CSV, con aviso de muestreo.
- `--max-sheets` (12): máximo de hojas de cada libro Excel.
- `--check-overlaps`: comprueba intersecciones positivas entre polígonos (puede ser costoso y no siempre pertinente).
- `--hash-inputs`: añade huella SHA-256 de cada archivo de entrada; aumenta tiempo de ejecución con archivos grandes.
- `--manifest`: referencias de áreas y tolerancias explícitas por fichero/capa.
- `--arcgis-evidence`: contrasta la validez GEOS con resultados de Check Geometry para shapefiles. Requiere Pyogrio para leer el FID real. Consulta [el formato de evidencia](references/arcgis-evidence.md).
- `--formula-checks`: controla constantes, blancos, recorte a cero, impacto de fugas, prorrateos mensuales y literales numéricos. Consulta [el formato de reglas](references/formula-checks.md).
- `--class-area-checks`: concilia una o más clases SIG con una o más celdas Excel y conserva el desglose. Consulta [el formato de conciliación](references/class-area-checks.md).
- `transition_accounting` en el manifiesto SIG–Excel contrasta la asignación de una transición entre bosque y manglar. Consulta [el formato del control](references/transition-checks.md).
- `--annual-rate-checks`: detecta tasas anuales iguales sin pérdida anual listada en el inventario del dominio. Consulta [el formato del control](references/annual-rate-checks.md).
- `--parameter-checks`: contrasta valores, unidades y periodos documentados con usos en Excel. Consulta [el formato de parámetros](references/parameter-checks.md).
- `--soc-checks`: reconstruye COS con cohortes configuradas y contrasta arrastre inicial, ecuaciones, fuente y unidad del factor. La lectura de metadatos del MR en PDF requiere PyMuPDF. Consulta [el formato COS](references/soc-checks.md).
- `--workbook-comparisons`: contrasta valores, fórmulas y cachés por hoja y celda entre dos libros. Consulta [el formato de comparación](references/workbook-comparisons.md).
- `--column-mapping-checks`: detecta inversiones entre columnas rotuladas y filas del modelo. Consulta [el formato del cotejo](references/column-mapping-checks.md).
- `--workbook-structure-checks`: inventaría vínculos externos y comprueba nombres de hojas citados en las instrucciones. Consulta [el formato del control](references/workbook-structure-checks.md).
- `--monitoring-period-checks`: contrasta rótulos o fechas con el periodo documentado y señala línea base inicial sin prorrateo y ceros fijos. Consulta [el formato del control](references/monitoring-period-checks.md).
- `--reported-reduction-checks`: extrae cifras y años de un PDF y los contrasta con resultados guardados y reconstruidos en varios libros. Requiere PyMuPDF. Consulta [el formato del control](references/reported-reduction-checks.md).
- `--conservation-checks`: contrasta superficies declaradas de conservación con clases retenidas y pérdidas de cobertura. Requiere PyMuPDF y GeoPandas. Consulta [el formato del control](references/conservation-checks.md).
- `--out`: elige una carpeta nueva fuera de las entradas para cada ejecución.

## Precauciones

1. La comparación de áreas requiere que las definiciones espaciales sean realmente comparables: recortes, exclusiones, años, clases, datum y unidades.
2. Las superficies planimétricas de CRS no equivalentes y particularmente EPSG:3857 pueden distorsionarse. No asumir validez metodológica por el mero cálculo.
3. Los polígonos solapados pueden causar doble conteo; la suma no equivale necesariamente al área de la unión.
4. Una lectura parcial no debe utilizarse para afirmar un total.
5. Una señal técnica **no es** una CAR/CLAR ni una evaluación de cumplimiento de Verra.
6. Las fórmulas de Excel no se recalculan. Las plantillas complejas no se fuerzan al modelo de tabla plana: solo se registran estadísticas estructurales. Una revisión de fórmulas o de tablas internas necesita configuración específica.
7. Por privacidad, el informe solo contiene estadísticas y metadatos, no filas completas ni coordenadas de entidades individuales.

## Implantación

Se recomienda mantener el paquete en GeoQA_Workspace durante el piloto. No copiarlo al directorio de skills de producción sin una decisión posterior explícita.

## Procedencia de ideas

Se han adoptado patrones generales de inspección de datos (`explore-data`), validación (`validate-data`) y revisión de código del repositorio público de Anthropic `anthropics/knowledge-work-plugins`. Este código y sus reglas de adaptación son una implementación independiente para GeoQA; no incorporan ni reemplazan las instrucciones normativas del flujo AFOLU actual.
