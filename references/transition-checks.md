# Contabilización de una transición SIG en ToolC

En una regla de `--class-area-checks`, selecciona la clase final en una capa cuyo dominio inicial represente bosque. Configura dos listas de celdas en la misma hoja, correspondientes a la aplicación del área en los componentes de bosque y manglar. Este modo usa `transition_accounting` en lugar de `cell` o `cells` en el nivel principal.

```json
{
  "schema_version": 1,
  "checks": [{
    "vector": "cobertura_bosque_ejemplo.shp",
    "class_field": "BNB_L",
    "class_value": "Manglar",
    "area": {"method": "attribute", "field": "Ha", "unit": "ha"},
    "workbook": "ToolC.xlsx",
    "sheet": "Mon_Def",
    "excel_unit": "ha",
    "absolute_tolerance_ha": 0.01,
    "source": "Anexo SIG y revisión de la pérdida desde bosque inicial",
    "transition_accounting": {
      "forest": {"cells": ["C24", "G24", "K24"]},
      "mangrove": {"cells": ["O24", "S24", "W24"]}
    }
  }]
}
```

Si existe una celda documentada que contiene el total específico de la transición, añade `"transition_cell": "A35"` al componente pertinente. El control coteja su valor con el total SIG. Para rastrear la asignación, exige que sea una celda de aplicación o que la aplicación la use como referencia directa o sumando simple en la misma hoja. Los vínculos directos múltiples se señalan para revisar posible doble asignación.

- `zero_applied` significa que todas las celdas configuradas tienen valor almacenado o cacheado de cero.
- `not_traceable` significa que el control carece de una asignación directa verificable. Un valor agregado podría incluir la transición. GeoQA no deduce su composición a partir de una coincidencia numérica.
- `blocked` significa que falta un valor numérico de aplicación. La caché se lee tal como se entregó. El programa no recalcula fórmulas ni recorre dependencias indirectas.

El control se limita a los dominios, celdas, periodo y unidades definidos por el revisor. El detalle SIG y las celdas de aplicación, con sus fórmulas textuales cuando existen, figuran en `class_area_comparisons` del informe JSON.
