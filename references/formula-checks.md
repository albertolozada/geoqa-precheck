# Controles de fórmulas por rango

Prepara un manifiesto con el libro, la hoja, el rango, el control y la referencia que lo justifica. Las rutas relativas parten de la carpeta del manifiesto.

```json
{
  "schema_version": 1,
  "checks": [
    {
      "path": "ToolC.xlsx",
      "sheet": "Tabla PD REDD+",
      "range": "B2:F42",
      "check": "expected_formula",
      "source": "Requisito de trazabilidad del rango calculado"
    },
    {
      "path": "ToolC.xlsx",
      "sheet": "Mon_Def",
      "range": "C32:W32",
      "check": "zero_floor",
      "source": "Control de resultados negativos en la fila de reducciones"
    }
  ]
}
```

```powershell
python -B scripts/precheck.py "RUTA_LIBRO.xlsx" --out "RUTA_SALIDA_NUEVA" --formula-checks "RUTA_MANIFIESTO.json" --hash-inputs
```

- `expected_formula` señala constantes y blancos por separado. Las constantes incluyen números, textos y ceros literales. La inspección identifica el tipo almacenado. La procedencia de la constante, incluido si se pegó manualmente, requiere evidencia adicional.
- `zero_floor` señala fórmulas de nivel superior del tipo `IF(x<0,0,x)`, sus variantes con comparación invertida o inclusiva y `MAX(0,x)` con dos argumentos en cualquier orden. En `IF` se exige que la rama de valor repita la expresión de la comparación, sin inferir equivalencia algebraica.
- `monthly_proration` contrasta el factor literal mensual de la fórmula con un tramo documentado de 1 a 12 meses completos.
- `embedded_parameters` inventaría los números escritos directamente dentro de las fórmulas.
- `zero_floor_impact` calcula la diferencia entre el resultado con y sin recorte a cero usando los operandos guardados.
- `zero_floor_leakage_impact` aísla la contribución del término de fugas cuando las fugas del proyecto valen cero.
- Una hoja ausente, un libro no incluido en las entradas o una fórmula no textual en un rango de truncamiento deja un aviso de cobertura. Los rangos deben tener límites explícitos y admiten hasta 100.000 celdas por regla. El perfil estructural y sus límites de muestreo se aplican por separado.

La lista completa de celdas y los patrones detectados están en `details.formula_checks` de `report.json`. El resumen de incidencias presenta los conteos y una muestra de coordenadas. El motor lee las fórmulas originales sin recalcularlas. El control de truncamiento se limita a las estructuras descritas. Las expresiones equivalentes con funciones distintas, fórmulas anidadas o macros requieren revisión aparte. Un patrón de truncamiento puede ser deliberado. Contrástalo con la regla de cálculo del expediente.

## Prorrateo mensual

Añade una entrada como esta a `checks`.

```json
{
  "path": "ToolC.xlsx",
  "sheet": "Mon_Def",
  "range": "C20:C21",
  "check": "monthly_proration",
  "period": {"start": "2023-05-31", "end": "2023-12-31"},
  "source": "Informe de monitoreo, tramo inicial documentado"
}
```

GeoQA cuenta meses completos por aniversario mensual. Si el mes final carece del día de inicio, usa su último día. Los tramos con días residuales requieren una convención aparte. El ejemplo espera `7/12`.

El control reconoce una fracción literal exterior `N/12`, una multiplicación `base*N/12` o `base*(N/12)` con el factor entre paréntesis a cualquiera de los lados. Una discrepancia genera `FORMULA_PRORATION_MISMATCH`. Una constante, un blanco, un factor obtenido de referencias o una fórmula fuera de los patrones admitidos genera `FORMULA_PRORATION_UNVERIFIED`. Las coincidencias se registran por celda en el JSON.

Configura solo celdas cuya función de prorrateo esté documentada. El control comprueba el factor literal y deja fuera la validación de la base anual, el recálculo y la interpretación de periodos por días.

## Parámetros escritos dentro de fórmulas

Añade al manifiesto una regla de rango, por ejemplo:

```json
{
  "path": "ToolC.xlsx",
  "sheet": "LB_Def_Bos",
  "range": "G33:AU34",
  "check": "embedded_parameters",
  "source": "Filas de eficiencia y ajuste de fugas"
}
```

GeoQA separa los operandos numéricos de las referencias a celdas, los nombres y el texto entre comillas. Clasifica los porcentajes explícitos, los prorrateos literales compatibles con el patrón mensual, los números entre cero y uno y otros números. Los literales simples 0 y 1 se excluyen en fórmulas con referencias, salvo cuando forman un porcentaje o parte de un prorrateo reconocido. Las expresiones aritméticas formadas solo por números se identifican por separado.

La alerta `FORMULA_EMBEDDED_NUMERIC_PARAMETERS` indica candidatos para revisar. El detalle `embedded_parameter_cells` conserva la fórmula y los literales de cada celda. El control se limita al rango configurado, deja sin comprobar las fórmulas no reconocidas y no evalúa si la constante está justificada, si tiene una fuente externa o si otras celdas dependen de ella.

## Impacto del recorte a cero

Añade una regla como esta a `checks`.

```json
{
  "path": "ToolC.xlsx",
  "sheet": "Mon_Def",
  "range": "O32",
  "check": "zero_floor_impact",
  "source": "Fórmula de reducciones del componente manglar",
  "unit": "tCO2e",
  "absolute_tolerance": 0.01
}
```

El control extrae la expresión de los patrones admitidos por `zero_floor` y la evalúa con números y referencias individuales a la misma hoja, con paréntesis, signos unarios y las operaciones suma, resta, multiplicación y división. Usa los valores numéricos almacenados o cacheados. Las referencias cruzadas, funciones dentro de la expresión, rangos, operandos no numéricos y errores aritméticos quedan fuera.

En `zero_floor_impacts`, el JSON conserva los operandos, el resultado sin recorte, el resultado con recorte, la diferencia **con menos sin recorte** y el resultado guardado. Advierte si el efecto supera la tolerancia o si falta o difiere el valor guardado. Un cero fijo aparece como celda sin fórmula de recorte compatible. La prueba mantiene fijos los operandos y no recalcula el libro ni valida los insumos, periodos o la ecuación metodológica.

## Impacto de sumar las fugas de línea base

Añade una regla por celda de resultado. Las referencias deben estar en la misma hoja.

```json
{
  "path": "ToolC.xlsx",
  "sheet": "Mon_Def",
  "range": "O32",
  "check": "zero_floor_leakage_impact",
  "baseline_leakage_cell": "O21",
  "project_leakage_cell": "O31",
  "source": "Reducciones de manglar y celdas de fugas aplicadas",
  "unit": "tCO2e",
  "absolute_tolerance": 0.01
}
```

El control exige una fórmula de recorte admitida con una expresión de la forma `duración * (otro_término + (fugas_base - fugas_proyecto))`. Cada referencia de fugas debe aparecer una sola vez en la expresión. Para cuantificar el efecto exige fugas de línea base positivas, fugas del proyecto exactamente iguales a cero y un multiplicador positivo.

Compara el resultado con el término aditivo y el contrafactual que pone a cero únicamente su insumo de línea base. Ambos cálculos mantienen el recorte original. El JSON `zero_floor_leakage_impacts` conserva la contribución antes del recorte y el aumento efectivo después del recorte. Advierte si el aumento efectivo supera la tolerancia y contrasta el cálculo original con el resultado guardado. El contrafactual aísla el término en el libro. La regla metodológica y la validez del periodo se revisan por separado.
