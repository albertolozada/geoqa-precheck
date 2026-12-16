# Cambios de GeoQA Precheck

## 0.2.0 · 2026-12-16

- Añade `scripts/spatial_qa.py`, un agente de QA espacial entre capas: límite del proyecto, estratos, parcelas y capas de exclusión.
- Cada comprobación de `scripts/spatial_checks.py` tiene la misma interfaz: recibe el contexto y devuelve una lista de hallazgos con código, gravedad, entidades, detalle y ubicación.
- Comprobaciones nuevas: CRS ausente o en Web Mercator, geometrías vacías, inválidas o duplicadas, solapes entre polígonos, parcelas fuera del área, sobre el límite, cerca del borde, con longitud y latitud intercambiadas o en un estrato distinto del declarado, y solapes con otras capas. Validez y predicados se evalúan sobre la capa entera con shapely 2 y un índice STRtree.
- `scripts/qa_agent.py` interpreta cada hallazgo y propone una corrección. Solo dos casos se corrigen solos, y siempre en una copia: coordenadas intercambiadas y reparaciones con `make_valid` que conservan el tipo y cambian el área menos de un 0.1 %. El resto pasa a la cola de revisión humana con su motivo.
- `make_valid` solo informa; las copias corregidas se escriben con `--aplicar` en `corregidas/`.
- Registro de cambios, cola de revisión, capa de ubicaciones e informe PDF con tabla de hallazgos coloreada por gravedad, mapa de ubicación y una clave que separa datos automáticos [A], texto genérico [G] y apartados a completar por el revisor [M].
- Pruebas con datos corruptos a propósito: polígono en lazo, anillo que se toca a sí mismo, geometrías nulas y vacías, duplicados, punto sobre el límite, coordenadas intercambiadas, punto fuera y CRS ausente.
- Añade `requirements.txt` e integración continua con Python 3.10 y 3.12.

## 0.1.22 · 2026-12-10

- Los informes usan separadores simples en títulos, diagnósticos e intervalos de años.
- La prueba de comparación de libros acepta las dos formas en que openpyxl guarda un valor cacheado vacío.
- Añade `demo/make_demo_gif.py` para regenerar la animación del README sobre datos sintéticos.

## 0.1.21 · 2026-11-09

- Extrae superficies declaradas de conservación y las contrasta con cobertura retenida y transiciones de los dominios iniciales.

## 0.1.20 · 2026-11-09

- Contrasta reducciones de deforestación declaradas en el PDF con importes y periodos de los anexos Excel.
- Distingue valores guardados, resultados reconstruibles por resta y coincidencias de años.

## 0.1.19 · 2026-11-09

- Contrasta los bloques de Excel con las fechas de monitoreo y distingue rótulos de año y fechas exactas.
- Verifica el prorrateo inicial de línea base y distingue un cero fijo de un resultado por fórmula.

## 0.1.18 · 2026-11-09

- Detecta y cuantifica cuánto aumenta la reducción al sumar fugas de línea base cuando las del proyecto valen cero.
- Distingue la contribución antes del recorte y el aumento efectivo después de conservar el recorte a cero.

## 0.1.17 · 2026-11-09

- Cuantifica el efecto del recorte a cero con los operandos guardados de fórmulas escalares compatibles.
- Compara el valor reconstruido con el guardado y separa los ceros fijos de las fórmulas de recorte.

## 0.1.16 · 2026-11-09

- Identifica vínculos registrados a libros externos y las fórmulas que los usan.
- Coteja nombres de hojas entre comillas en rangos de instrucciones configurados.

## 0.1.15 · 2026-11-09

- Detecta porcentajes, prorrateos y otros literales numéricos insertados en fórmulas de rangos configurados.
- Conserva la fórmula y los candidatos por celda, y distingue las expresiones aritméticas que solo contienen números.

## 0.1.14 · 2026-11-09

- Compara columnas de escenarios en orden directo y cruzado con las filas del modelo, por año y con tolerancia explícita.
- Distingue inversiones, diferencias de otro tipo, filas ambiguas y valores no disponibles.

## 0.1.13 · 2026-11-09

- Compara pares explícitos de libros Excel por hoja y celda, incluidos valores, fórmulas y cachés.
- Registra huellas SHA-256 y alerta cuando dos libros del mismo nombre tienen contenido binario diferente.

## 0.1.12 · 2026-11-09

- Extrae del PDF la fuente, el campo de unidad y el valor aplicado del SOCeq.
- Verifica el horizonte y la conversión en ToolC y señala por separado las discrepancias de fuente, unidad y valor.

## 0.1.11 · 2026-11-09

- Contrasta COS aplicado y reconstruido por cohorte y escenario.
- Señala arrastre de cohortes completas cuando la emisión inicial se prorratea y diferencias entre ecuaciones documentadas y totales del libro.

## 0.1.10 · 2026-11-09

- Contrasta la trazabilidad de una transición SIG en las celdas de aplicación de bosque y manglar.
- Distingue asignación directa, ceros aplicados, valores agregados sin trazabilidad, posible asignación múltiple y celdas sin caché.

## 0.1.9 · 2026-11-09

- Contrasta parámetros de superficie y tasas documentadas con celdas de Excel.
- Distingue diferencias comparables de diferencias nominales con distinta base de unidad o periodo.

## 0.1.8 · 2026-11-09

- Contrasta tasas anuales repetidas de Excel con un inventario cartográfico por año y dominio.
- Distingue las capas de cobertura de la evidencia de pérdida anual y conserva el desglose por celda y año.

## 0.1.7 · 2026-11-09

- Concilia grupos explícitos de clases SIG con sumas de celdas de una hoja Excel, con subtotales por clase y celda.
- Mantiene la compatibilidad con manifiestos de una clase y una celda.

## 0.1.6 · 2026-11-09

- Contrasta factores mensuales literales de Excel con las fechas documentadas y distingue celdas discrepantes, coincidentes y sin factor verificable.

## 0.1.5 · 2026-11-09

- Concilia superficies por clase SIG con celdas Excel, con unidades, método, referencia y tolerancia explícitos.
- Distingue sumas de atributos de mediciones geométricas y registra cobertura e incidencias de validez.

## 0.1.4 · 2026-11-09

- Detecta constantes y celdas vacías en rangos declarados como calculados.
- Identifica patrones de fórmulas que pueden recortar resultados negativos a cero y registra las celdas afectadas.

## 0.1.3 · 2026-11-09

- Separa la invalidez según GEOS de los defectos de Check Geometry confirmados por FID y huellas del shapefile.
- Conserva el método, la fuente y los registros de ArcGIS. Identifica coincidencias y resultados exclusivos de cada motor.
- Rechaza aplicar evidencia desactualizada o incompatible con la lectura. Conserva el bloqueo de áreas ante geometrías inválidas según GEOS o defectos confirmados por ArcGIS.

## 0.1.2 · 2026-11-09

- Bloquea la comparación de áreas si falla el control de solapamientos solicitado o detecta pares.
- Normaliza la orientación de los anillos para el área geodésica.
- Valida referencias y tolerancias finitas y exige una carpeta nueva de salida.

# Changelog

## 0.1.1 · 2026-11-09
- Distingue hojas Excel de estructura compleja y tablas planas.
- Evita advertencias espurias por cabeceras multinivel o celdas de plantilla vacías.
- Bloquea reconciliación de áreas si hay geometrías duplicadas o no poligonales en la capa.
- Diferencia ejecución completada sin notas de ejecución completada con observaciones.
- Añade pruebas para plantillas, duplicados geométricos, geometrías inválidas y solapamientos.
- 12/12 pruebas automatizadas correctas; pilotos en proyectos reales, fuentes intactas.

## 0.1.0 · 2026-11-09
- Primera implementación aislada de revisión GeoPackage, Shapefile, GeoJSON, GeoTIFF, CSV, XLSX.
- Controles de estructura, CRS, geometría, áreas y metadatos.
- Informes JSON/Markdown/CSV, umbrales explícitos, no alteración de originales.
