# Conservación declarada y cobertura retenida

Incluye ambas capas entre las entradas. Configura la página PDF (desde 1) y una capa por dominio inicial. En cada capa, identifica la clase retenida y todas las clases finales que representan salida de la cobertura inicial. Las rutas relativas parten del manifiesto.

```json
{
  "schema_version": 1,
  "checks": [{
    "source": "MR, Tabla 6 y cartografía del Anexo D",
    "report": {"path": "MR.pdf", "page": 42},
    "absolute_tolerance_ha": 0.5,
    "domains": {
      "forest": {
        "vector": "cobertura_bosque_ejemplo.shp",
        "class_field": "BNB_L", "area_field": "Ha", "area_unit": "ha",
        "retained_class": "Bosque", "loss_classes": ["No bosque", "Manglar"]
      },
      "mangrove": {
        "vector": "cobertura_manglar_ejemplo.shp",
        "class_field": "BNB_L", "area_field": "Ha", "area_unit": "ha",
        "retained_class": "Manglar", "loss_classes": ["No bosque", "Bosque"]
      }
    }
  }]
}
```

```powershell
python -B scripts/precheck.py "cobertura_bosque_ejemplo.shp" "cobertura_manglar_ejemplo.shp" --out "RUTA_NUEVA" --conservation-checks "RUTA_MANIFIESTO.json" --hash-inputs
```

La extracción reconoce una afirmación única del tipo `conservation of 2,450.0 hectares of terrestrial forests and 720.0 hectares of mangroves` en un PDF con texto. Un formato distinto bloquea el cotejo. Para GeoPackage, indica también `layer` en el dominio.

Se suman atributos de área en ha o m², convertidos a hectáreas. La suma del dominio inicial es la cobertura retenida más las transiciones. La regla se bloquea si faltan campos o valores, hay clases sin mapear o la lectura es parcial. El detalle conserva el desglose y el número de geometrías inválidas según GEOS. Las superficies se basan en atributos del expediente. La validación topológica, los cambios netos fuera del dominio inicial y la atribución causal quedan fuera de este contraste.

`REPORTED_CONSERVATION_EXCEEDS_RETAINED_COVER` señala que el área declarada supera la cobertura retenida y que existen transiciones por encima de la tolerancia configurada. El JSON `conservation_checks` conserva la huella del PDF y las cifras del dominio inicial, la cobertura retenida y cada transición. La tolerancia es técnica y debe documentarse.
