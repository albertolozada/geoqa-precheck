# Contraste de validez GEOS con Check Geometry

Ejecuta ArcGIS Check Geometry sobre el shapefile completo y conserva la tabla y las huellas SHA-256 de los componentes de entrada de esa misma ejecución. Prepara una entrada por shapefile en el manifiesto. Indica el método `ESRI` u `OGC` y una fuente que identifique la ejecución. Transcribe el `FEATURE_ID` de ArcGIS como `fid` y la descripción geométrica como `problem`. Excluye avisos de índice espacial. Usa `problems: []` únicamente si Check Geometry terminó y la capa no tiene defectos geométricos en su tabla de resultados.

```json
{
  "schema_version": 1,
  "checks": [{
    "path": "capas/proyecto.shp",
    "method": "ESRI",
    "source": "ArcGIS Desktop 10.8, Check Geometry, fecha y tabla de evidencia",
    "sha256": {
      ".shp": "<huella SHA-256 del .shp>",
      ".shx": "<huella SHA-256 del .shx>",
      ".dbf": "<huella SHA-256 del .dbf>"
    },
    "problems": [{"fid": 17, "problem": "self intersections"}]
  }]
}
```

Sustituye los marcadores por 64 caracteres hexadecimales en minúsculas. Añade las huellas de `.prj` y `.cpg` cuando existan. Las rutas relativas se resuelven desde el manifiesto. Usa un manifiesto distinto para comparar otro método de ArcGIS con la misma capa.

```powershell
python -B scripts/precheck.py "RUTA_CAPA.shp" --out "RUTA_SALIDA_NUEVA" --arcgis-evidence "RUTA_MANIFIESTO.json"
```

GeoQA valida las huellas antes y después de leer el shapefile y cruza el FID físico mediante Pyogrio. El manifiesto es una transcripción aportada por el revisor. La validación de huellas vincula los archivos a la evidencia, cuya procedencia debe verificarse por separado. GeoQA no invoca ArcGIS. El cruce se aplica a shapefiles completos. Una lectura parcial, un cambio de huella o un FID inexistente bloquean la aplicación de la evidencia.

- `GEOS_INVALID_GEOMETRY` identifica invalidez según GEOS sin coincidencia en los defectos por FID de la evidencia aplicable, o sin evidencia ArcGIS aplicada. El mensaje distingue ambos escenarios.
- `ARCGIS_CONFIRMED_GEOMETRY_DEFECT` identifica entidades con defectos en la ejecución de ArcGIS aportada. Incluye las coincidencias con GEOS y los casos exclusivos de ArcGIS. El JSON conserva las filas de origen con sus FID y motivos.
- `ARCGIS_EVIDENCE_NOT_APPLIED` indica que el cruce no pudo establecerse. La comprobación GEOS sigue informándose.

El campo `invalid_geometries` conserva el total según GEOS. Para saber qué parte queda fuera del resultado de ArcGIS, consulta `arcgis_geometry_check.geos_only` con estado `matched`. Los resultados de validez geométrica se interpretan según el motor y el método usados. Una alerta GEOS o un defecto confirmado en ArcGIS puede impedir una reconciliación de superficie, según los controles de completitud del programa.
