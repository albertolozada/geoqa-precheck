---
name: geoqa-precheck
description: Ejecuta controles preliminares, reproducibles y de solo lectura sobre datos geoespaciales y tabulares (GeoPackage, Shapefile, GeoJSON, GeoTIFF, CSV y Excel), detectando problemas técnicos de CRS, geometrías, atributos, áreas y metadatos; produce un informe independiente para análisis SIG o apoyo a auditoría AFOLU. No reemplaza afolu-audit-reviewer ni emite CAR/CLAR.
---

# GeoQA Precheck

## Identidad y frontera de seguridad

Esta es una **skill independiente y opcional**. No edites, invoques automáticamente, sustituyas ni cambies la skill `afolu-audit-reviewer`. Solo úsala cuando el usuario quiera un prechequeo SIG/tabular o dé permiso para ejecutarlo en un proyecto. Es útil también para análisis geoespaciales no relacionados con auditoría.

La finalidad es obtener **evidencias técnicas preliminares**. Una incidencia de GeoQA no equivale a una no conformidad. No declares CAR, CLAR, cierre o cumplimiento metodológico con sus resultados. Si el usuario pide un hallazgo, devuelve los hechos y remite al flujo de auditoría principal con requisito exacto y soporte documental.

## Recursos

- Ejecutable: `scripts/precheck.py`
- Reglas interpretativas: `references/interpretation.md`
- Ejemplo de manifiesto de áreas: `references/area_manifest.example.json`
- QA espacial entre capas: `scripts/spatial_qa.py` (comprobaciones en `scripts/spatial_checks.py`, decisiones en `scripts/qa_agent.py`, informe en `scripts/pdf_report.py`)
- Reglas de la QA espacial: `references/spatial-qa.md`
- Pruebas: `tests/test_precheck.py`, `tests/test_spatial_qa.py`
- Documentación: `README.md`

## Ejecución segura

1. Confirma las rutas de entrada; identifica los archivos que van a inspeccionarse.
2. Ejecuta **en lectura**. Sitúa `--out` fuera de las carpetas originales y elige una carpeta de salida nueva.
3. Verifica que Python tenga `geopandas`, `fiona`, `pyproj`, `shapely`, `rasterio` y `openpyxl`; ante dependencias ausentes registra el bloqueo, sin improvisar.
4. Ejecuta:
   `python scripts/precheck.py "RUTA_ENTRADA" --out "RUTA_SALIDA"`
5. Examina `report.json`, `report.md` e `issues.csv`. Distingue alertas, limitaciones, datos muestreados y archivos no procesados.
6. Para comparar áreas, prepara un manifiesto con la referencia documental explícita y tolerancias **justificadas**, y añade `--manifest "manifest.json"`. No inventes umbrales ni declares conformidad sin ellos.
7. Entrega observaciones junto con las rutas de evidencia. La clasificación normativa queda fuera del alcance.
8. No cambies ni reemplaces el original de `afolu-audit-reviewer` ni ningún archivo de proyecto.

## Controles existentes v0.2.0

**Vectores:** capas en GeoPackage; CRS; geometrías nulas, vacías o inválidas; WKB duplicado; distribución de tipos; suma de áreas de polígonos válidos; área geodésica en CRS geográfico, planimétrica en proyectado; comparación con área declarada, únicamente con fuente provista; solapamientos opcionales.

Usa `--arcgis-evidence` cuando dispongas de una ejecución completa de Check Geometry y huellas de sus shapefiles de entrada. Distingue la invalidez según GEOS de los defectos registrados por ArcGIS, conservando método, fuente y FID. Revisa `references/arcgis-evidence.md` para preparar e interpretar la evidencia.

**Ráster:** metadatos de proyección, extensión, resolución, tamaño, bandas y NoData. Sin análisis temático ni QA de píxeles en esta versión.

**Tablas:** forma, cabeceras repetidas/vacías, filas idénticas, ID repetidos, nulos por columna, ancho irregular. Excel: lectura de valores cacheados sin recálculo de fórmulas. Detecta hojas de plantilla/multicabecera y omite en ellas los controles de cabeceras y filas duplicadas para evitar falsos positivos. El número de filas/hojas puede limitar la revisión.

**Salidas:** JSON estructurado, Markdown legible y CSV de incidencias. Estados: `info`, `warning`, `blocked`; no son categorías CAR/CLAR.

Para revisar fórmulas, configura los rangos y documenta la regla de cálculo. Usa `--formula-checks` con el esquema de `references/formula-checks.md`. Para prorrateos mensuales, indica las fechas del tramo documentado y contrasta el factor literal de la fórmula con el número de meses completos.

Usa `embedded_parameters` para inventariar porcentajes, fracciones mensuales y otros literales numéricos en rangos de fórmulas configurados. Contrasta la función y la fuente de cada candidato con el expediente.

Usa `zero_floor_impact` para reconstruir el resultado con y sin recorte a cero a partir de los operandos guardados. Distingue el efecto del recorte, el resultado guardado y las celdas que contienen un cero fijo.

Usa `zero_floor_leakage_impact` para aislar el efecto de un término aditivo de fugas de línea base menos proyecto cuando las fugas del proyecto son cero. Configura las dos celdas de fugas y conserva el mismo recorte en ambos cálculos.

Para conciliar superficies SIG por clase con Excel, configura las clases y las celdas que integran cada comparación, el método de superficie, las unidades y la referencia. Usa `--class-area-checks` y consulta `references/class-area-checks.md`. Verifica que las clases, los periodos y los dominios sean equivalentes.

Para contrastar la contabilización de una transición en los componentes de bosque y manglar, usa `transition_accounting` dentro de `--class-area-checks`. Selecciona la clase de destino en una capa cuyo dominio inicial esté documentado. Consulta `references/transition-checks.md` y distingue los ceros aplicados de los valores agregados sin trazabilidad directa.

Para detectar tasas anuales repetidas sin respaldo en el inventario cartográfico, usa `--annual-rate-checks`. Documenta las celdas, los años, el dominio y el alcance del inventario. Clasifica las capas de cobertura y de pérdida anual según su contenido documentado. Consulta `references/annual-rate-checks.md`.

Para contrastar parámetros de un informe con los usos en Excel, usa `--parameter-checks`. Conserva el valor, la unidad, el periodo atribuible y la referencia exacta a cada fuente. Consulta `references/parameter-checks.md`.

Para contrastar COS entre escenarios y dominios, usa `--soc-checks`. Configura las celdas de cohortes, factor y emisión aplicada, y documenta sus unidades y su alcance. Consulta `references/soc-checks.md` para distinguir reconstrucción anual, arrastre de la cohorte inicial y comparación de ecuaciones documentadas.

Para cotejar fuente y unidad del SOCeq, configura `factor_metadata` en el mismo manifiesto. Indica las páginas y los encabezados del PDF y las celdas del stock, su anotación, la conversión y el factor. Verifica los campos de unidad y valor aplicado por separado.

Para comparar dos entregas Excel, usa `--workbook-comparisons` e identifica cada libro por ruta y origen. Consulta `references/workbook-comparisons.md`. Separa cambios de contenido y de caché, y usa las huellas para distinguir archivos del mismo nombre.

Para contrastar columnas de línea base y proyecto de una tabla con las filas del modelo, usa `--column-mapping-checks`. Documenta los roles, el año y la unidad. Consulta `references/column-mapping-checks.md`.

Usa `--workbook-structure-checks` para inventariar vínculos externos de Excel y comprobar nombres de hojas citados entre comillas en un rango de instrucciones. Consulta `references/workbook-structure-checks.md`.

Usa `--monitoring-period-checks` para contrastar los bloques de Excel con un intervalo de monitoreo documentado, comprobar el prorrateo inicial de línea base e identificar ceros fijos. Consulta `references/monitoring-period-checks.md`.

Usa `--reported-reduction-checks` para contrastar cifras de reducción y periodos del MR con los libros anexos. Separa resultados guardados de importes reconstruibles y conserva la referencia del anexo citado. Consulta `references/reported-reduction-checks.md`.

Usa `--conservation-checks` para contrastar áreas declaradas de conservación con la cobertura retenida y las transiciones en los dominios iniciales. Consulta `references/conservation-checks.md`.

## QA espacial entre capas

Usa `scripts/spatial_qa.py` cuando haya que cruzar capas: límite (`--area`), estratos (`--strata` con `--stratum-field`), parcelas (`--points`) y capas de exclusión (`--other`). Ejemplo:

`python scripts/spatial_qa.py --strata "estratos.gpkg" --stratum-field stratum --points "parcelas.gpkg" --other "area_protegida.gpkg" --pdf --out "RUTA_SALIDA"`

1. Ejecuta primero sin `--aplicar` y revisa `hallazgos.csv` y `revision_humana.csv`.
2. Solo con permiso del usuario añade `--aplicar`: escribe copias corregidas en `corregidas/` con las propuestas automáticas (coordenadas intercambiadas y reparaciones con `make_valid` que conservan tipo y área). Nunca sustituyas las capas originales por esas copias.
3. No resuelvas por tu cuenta los casos de revisión humana: presenta el hallazgo, el motivo y la acción propuesta.
4. En el PDF, los apartados [M] los completa el revisor. No los rellenes con conclusiones propias.
5. Las salidas contienen FID y ubicaciones; trátalas con la misma confidencialidad que las entradas.

## Restricciones importantes

- Un área calculada no es necesariamente un área metodológicamente válida. CRS proyectado distinto de igual-área, geometrías superpuestas y límites de muestreo exigen revisión.
- No se comparan automáticamente capas de semántica diferente; toda equivalencia debe justificarse antes de cualquier reconciliación.
- Activa `--check-overlaps` si las superficies deben ser mutuamente excluyentes. Si se detectan solapamientos o se omite un control aplicable, se bloquea la comparación de áreas.
- El código no ejecuta conexiones de red ni modifica datos fuente. Crea únicamente archivos de informe en `--out`.
- Los controles y la cantidad de filas revisadas deben quedar visibles en el informe.

## Criterio para integración futura

No integrar automáticamente con otras skills. Solo recomendar uso habitual tras pruebas positivas, revisión de falsos positivos, trazabilidad de entrada/salida y aprobación expresa del usuario.
