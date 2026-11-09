# Conciliación de superficies SIG por clase con Excel

Incluye el vector y cada libro entre las entradas del comando. Configura una regla por comparación. Las rutas relativas se resuelven desde el manifiesto. Para GeoPackage, añade el nombre de la capa con `layer`.

```json
{
  "schema_version": 1,
  "checks": [{
    "vector": "cobertura_referencia_ejemplo.shp",
    "class_field": "BNB_L",
    "class_value": "Bosque",
    "area": {"method": "attribute", "field": "Ha", "unit": "ha"},
    "workbook": "ToolC.xlsx",
    "sheet": "LB_Def_Bos",
    "cell": "C8",
    "excel_unit": "ha",
    "absolute_tolerance_ha": 0.01,
    "source": "Bosque 2023 de la región de referencia; tolerancia técnica de comparación"
  }]
}
```

```powershell
python -B scripts/precheck.py "RUTA_VECTOR" "RUTA_LIBRO" --out "RUTA_NUEVA" --class-area-checks "RUTA_MANIFIESTO.json" --hash-inputs
```

- `attribute` suma el campo indicado para todas las entidades de la clase. Admite `ha` y `m2`. Las geometrías inválidas según GEOS se cuentan aparte. El total representa los atributos entregados. La exactitud topológica requiere un control independiente.
- `geometry` mide las geometrías seleccionadas. Usa `"area": {"method": "geometry"}`. Requiere CRS y polígonos completos y válidos, sin duplicados geométricos exactos. Un defecto confirmado por ArcGIS en la capa bloquea la comparación. Con `--check-overlaps`, la comparación también se bloquea si el control de solapamientos aplicable en la capa detecta pares o queda incompleto. Las áreas son sumas por entidad. Si interesa la superficie de la unión, calcúlala y contrástala por separado.
- La clase se filtra por igualdad exacta del valor. Lectura parcial, clases sin asignar, clase ausente o valores de superficie no válidos bloquean el contraste. Excel se lee en modo de solo lectura. Se usa el valor almacenado o cacheado de la celda. Una fórmula sin caché numérica bloquea el contraste.
- El delta es **SIG menos Excel** en hectáreas. El porcentaje usa Excel como denominador cuando es distinto de cero. Sin tolerancia, el delta es informativo. Documenta el fundamento del umbral y la equivalencia del año, dominio y definición de clase.

El detalle aparece en `class_area_comparisons` de la capa en `report.json`. Los controles de fórmulas y la evidencia ArcGIS pueden activarse en la misma ejecución.

## Agrupar clases y celdas

Para sumar las transiciones de pérdida de bosque dentro de un dominio, selecciona la capa de ese dominio y sustituye `class_value` por `"class_values": ["No bosque", "Manglar"]`. Para sumar los valores de varios tramos de la misma hoja, sustituye `cell` por `"cells": ["C24", "G24", "K24"]`. Ambas listas son explícitas. Usa otra regla para un dominio distinto.

El JSON conserva `gis_components` por clase y `excel_components` por celda, todos en hectáreas. Las clases o celdas repetidas se rechazan. Una clase ausente o una celda sin valor numérico bloquea toda la comparación y evita publicar un total parcial. Mantén una sola unidad para las celdas de cada regla. El control suma valores almacenados o cacheados y requiere que el revisor confirme que los tramos pueden sumarse y representan el mismo periodo que el contraste SIG.
