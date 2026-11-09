# Guía de interpretación de GeoQA

## Alcance

GeoQA es un chequeo técnico previo. El informe no demuestra por sí solo incumplimiento, elegibilidad, exactitud cartográfica o conformidad metodológica.

## Lectura de señales

- **info**: metadato o comparación informativa, no un resultado aprobatorio.
- **warning**: indicio cuantificado para examinar. No implica un hallazgo de auditoría.
- **blocked**: no pudo realizarse una verificación completa. No significa que el dato incumpla.

## Áreas

Cuando el CRS es proyectado, se calcula área planimétrica usando la unidad lineal declarada por el CRS. Cuando el CRS es geográfico, se transforma a EPSG:4326 para área geodésica sobre el elipsoide WGS84. Ambos resultados pueden diferir de los requeridos por una metodología o convención del proyecto.

Una comparación solo se considera evaluable si: (i) lectura completa, (ii) CRS definido, (iii) todas las geometrías relevantes válidas y presentes, y (iv) la referencia documental/semántica es aplicable. Los umbrales no están predefinidos.

Si hay solapamientos, las sumas de áreas **no equivalen necesariamente** al área de la unión. La comprobación de solapamientos es opcional y no significa automáticamente error, porque en algunas capas los solapamientos son intencionados.

## Tablas

La lectura de Excel usa valores cacheados y no recalcula fórmulas. Cuando la primera fila parece una cabecera tabular, GeoQA ejecuta controles de columnas y filas. Si detecta títulos o encabezados multinivel, clasifica la hoja como plantilla compleja y no afirma que sus celdas vacías o sus filas repetidas sean errores. No inspecciona automáticamente las tablas internas ni verifica fórmulas de plantillas complejas. Las muestras son indicativas; para reconciliación exhaustiva configurar límites suficientemente grandes.

## Protocolo para auditorías

1. Identificar archivo, capa, hoja, periodo y versión.
2. Comprobar manualmente significado de variables, clases y superficies.
3. Reproducir el cálculo, registrar métodos, CRS y fecha.
4. Contrastar con el PD/MR/Workbook y requisito aplicable **en la skill principal**.
5. Evitar CAR/CLAR basadas únicamente en un diagnóstico automático.
