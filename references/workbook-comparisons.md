# Comparación de versiones Excel

Incluye ambos libros entre las entradas y configúralos por separado en el manifiesto. Las rutas relativas parten de la carpeta del manifiesto. `before` y `after` indican la dirección del cotejo. Puedes indicar la versión declarada como contexto, incluso cuando ambas entregas usen el mismo nombre.

```json
{
  "schema_version": 1,
  "checks": [{
    "before": "PD/ToolC_v6.0.xlsx",
    "after": "MR/ToolC_v6.0.xlsx",
    "label": "ToolC del PD → ToolC del MR",
    "declared_version": "v6.0 en ambos nombres",
    "source": "Paquete de entrega, anexos B02 y A.1"
  }]
}
```

```powershell
python -B scripts/precheck.py "PD/ToolC_v6.0.xlsx" "MR/ToolC_v6.0.xlsx" --out "RUTA_NUEVA" --workbook-comparisons "RUTA_MANIFIESTO.json"
```

GeoQA lee los dos libros en modo de solo lectura, primero con las fórmulas y luego con sus resultados guardados. Los archivos se identifican por ruta y SHA-256, aunque compartan nombre. Se comprueba de nuevo la huella al terminar el cotejo. La alerta `SAME_NAME_WORKBOOKS_DIFFER` indica diferencia binaria. El detalle permite establecer si cambió el contenido de celdas.

- **Cambios de contenido.** Incluyen valores añadidos, retirados o distintos, fórmulas añadidas, retiradas o modificadas y sustituciones entre valor y fórmula. Las fórmulas se comparan como texto. Cambios como `=K20` a `=+K20` se registran y requieren interpretación.
- **Cambios solo de caché.** El contenido de fórmula coincide y su resultado guardado difiere. Cada celda se cuenta una vez. El control no recalcula Excel ni atribuye una causa a la diferencia guardada.
- **Alcance.** Alinea por nombre de hoja y coordenada. Registra hojas añadidas y retiradas. Se cotejan todas las hojas dentro de los límites de 10.000 filas, 1.024 columnas por hoja y 100.000 celdas cambiadas por par. Superar un límite bloquea el cotejo del par. El control deja fuera estilos, comentarios, macros y relaciones externas. Una diferencia binaria puede existir aunque todas las celdas cotejadas coincidan.

El resultado completo está en `workbook_comparisons` de `report.json`, con valores tipados y fórmulas antes y después por celda. Los avisos de hoja y par aparecen en los resúmenes Markdown y CSV.
