# QA espacial entre capas (`spatial_qa.py`)

## Alcance

`precheck.py` revisa cada archivo por separado. `spatial_qa.py` cruza las capas de un proyecto entre sí: límite, estratos, parcelas y capas con las que no debería solaparse (áreas protegidas, otros proyectos). Las dos herramientas se complementan; ninguna emite hallazgos de auditoría.

## Roles de las capas

| Opción | Rol | Uso |
|---|---|---|
| `--area` | area | Límite del proyecto. Si falta, se usa la unión de los estratos. |
| `--strata` | strata | Polígonos que deberían ser excluyentes. `--stratum-field` indica el campo del estrato. |
| `--points` | points | Parcelas o puntos de verificación. `--point-stratum-field` indica el estrato declarado (por defecto, el mismo nombre). |
| `--other` | other | Capas con las que se mide el solape. |

Las distancias se miden en la zona UTM que corresponde a los datos y las superficies en una proyección azimutal de Lambert de igual área centrada en ellos.

## Comprobaciones

Todas comparten la misma interfaz: reciben el contexto y devuelven una lista de hallazgos (`Finding`) con comprobación, código, gravedad, capa, entidades (FID), detalle, ubicación y valores.

| Comprobación | Código | Gravedad | Decisión del agente |
|---|---|---|---|
| crs | `MISSING_CRS` | blocked | Revisión; si las coordenadas están en rango de grados sugiere EPSG:4326 sin aplicarlo |
| crs | `WEB_MERCATOR` | warning | Informativa: se mide en CRS locales |
| crs | `GEOGRAPHIC_CRS` | info | Informativa |
| empty_geometry | `EMPTY_GEOMETRY` | warning | Revisión |
| invalid_geometry | `INVALID_GEOMETRY` | warning | Automática si `make_valid` conserva el tipo y cambia el área menos de un 0.1 %; si no, revisión |
| duplicate_geometry | `DUPLICATE_GEOMETRY` | warning | Automática si los atributos también coinciden (se conserva la primera); si no, revisión |
| overlap | `OVERLAPPING_POLYGONS` | warning | Revisión |
| points_vs_area | `SWAPPED_COORDINATES` | warning | Automática: intercambiar longitud y latitud |
| points_vs_area | `POINT_ON_BOUNDARY` | warning | Revisión |
| points_vs_area | `POINT_OUTSIDE_AREA` | warning | Revisión |
| points_vs_area | `POINT_NEAR_EDGE` | info | Informativa (umbral `--edge-m`, 30 m por defecto) |
| point_stratum | `WRONG_STRATUM` | warning | Revisión. Los puntos dentro de un solape entre estratos no se juzgan |
| overlap_with_other | `OVERLAP_WITH_OTHER_LAYER` | warning | Revisión |

Un punto se considera sobre el límite si está a menos de `--boundary-tol-m` (0.5 m por defecto). Solo se propone intercambiar coordenadas cuando el punto cae fuera, su primer valor está en rango de latitud y el punto intercambiado cae dentro del área.

## Por qué casi todo va a revisión humana

Una corrección automática solo es aceptable cuando los datos no admiten otra explicación. Un solape entre estratos se puede resolver a favor de cualquiera de los dos; una parcela fuera puede tener mal la coordenada o el límite puede estar mal digitalizado; un estrato declarado distinto puede ser un error del atributo o del mapa. En esos casos el agente explica el motivo y deja la decisión a quien revisa.

## Salidas

| Archivo | Contenido |
|---|---|
| `hallazgos.csv` | Un hallazgo por fila con su decisión, acción, motivo, valor antes y después y si se aplicó |
| `registro_cambios.csv` | Propuestas automáticas y de revisión |
| `revision_humana.csv` | Solo los casos que requieren una decisión |
| `hallazgos.gpkg` | Ubicación de cada hallazgo en EPSG:4326 |
| `corregidas/*_corregida.gpkg` | Con `--aplicar`: copias con las correcciones automáticas |
| `mapa_hallazgos.png`, `informe_qa.pdf` | Con `--pdf`: mapa numerado e informe |
| `resumen.json` | Parámetros, CRS usados, recuentos y hallazgos |

A diferencia de `precheck.py`, estas salidas contienen FID y ubicaciones de entidades concretas, porque sin ellas no se puede revisar un caso. Conviene tratarlas con la misma confidencialidad que los datos de entrada.

## Clave del informe

- **[A]** dato calculado automáticamente a partir de las capas.
- **[G]** texto genérico de la herramienta, igual en todos los informes.
- **[M]** apartado que debe completar la persona que revisa.
