# Vínculos externos y hojas citadas en instrucciones

Incluye el libro entre las entradas y configura los rangos cuyo texto cite nombres de hojas entre comillas. Las rutas relativas parten del manifiesto.

```json
{
  "schema_version": 1,
  "checks": [{
    "workbook": "ToolC.xlsx",
    "source": "Anexo de cálculo e instrucciones del libro",
    "instructions": [{"sheet": "Instrucciones", "range": "C7"}]
  }]
}
```

```powershell
python -B scripts/precheck.py "RUTA_TOOLC.xlsx" --out "RUTA_NUEVA" --workbook-structure-checks "RUTA_MANIFIESTO.json"
```

- El control lee el índice de vínculos del paquete Excel y lo cruza con referencias externas explícitas en fórmulas. Resuelve el nombre de archivo declarado por el paquete y registra la hoja y celda que lo usa. Un vínculo registrado sin fórmula localizada y un vínculo de índice sin destino resuelto se informan por separado. Los destinos externos se leen como metadatos y no se abren ni se comprueba su disponibilidad.
- El cotejo de instrucciones reconoce comillas rectas, curvas y angulares. Trata los nombres citados como candidatos a hojas y verifica su existencia sin distinguir mayúsculas y minúsculas. Elige celdas dedicadas a nombrar hojas. Los textos libres pueden citar otros conceptos.
- El barrido de fórmulas admite hasta 10.000 filas y 1.024 columnas por hoja. Los límites o fórmulas no interpretadas generan un aviso de cobertura. Los nombres definidos, las referencias dinámicas, las consultas, las macros y otros tipos de conexión quedan fuera del barrido de fórmulas.

El resultado `details.workbook_structure_checks` conserva vínculos, fórmulas y citas por celda. Los metadatos de destino muestran el nombre del archivo. Una fórmula explícita puede contener una ruta como parte de su propio texto.
