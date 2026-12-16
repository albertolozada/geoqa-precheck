# geoqa-precheck

[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE) [![tests](https://github.com/albertolozada/geoqa-precheck/actions/workflows/tests.yml/badge.svg)](https://github.com/albertolozada/geoqa-precheck/actions/workflows/tests.yml)

**Read-only, reproducible pre-checks of the GIS layers, Excel workbooks and PDF reports delivered for a carbon project. It flags what deserves a closer look and refuses to compare what is not comparable. A spatial QA agent cross-checks the layers against each other, proposes corrections and writes a PDF report.**

![GeoQA Precheck run on a synthetic project](demo/demo.gif)

## Question

Before reading a project document in detail, can the delivered files themselves tell the reviewer where to look: a layer in the wrong CRS, overlapping strata, duplicated plots, a declared area that does not match the map, a spreadsheet formula clipped to zero, a reported reduction that does not match the annex?

## How it works

```mermaid
flowchart LR
    I[(Delivered files<br/>gpkg, shp, geojson, tif,<br/>csv, xlsx, pdf)] --> R[Read only<br/>with limits per file]
    M[Manifests<br/>declared values, tolerances<br/>and their source] --> C
    R --> C[Deterministic checks<br/>CRS, geometry, areas,<br/>formulas, periods, parameters]
    C --> S{Comparable?}
    S -- yes --> D[Difference against<br/>the declared value]
    S -- no --> B[Blocked, with the reason]
    D --> O[report.json<br/>report.md<br/>issues.csv]
    B --> O
```

Inputs are never modified, results go to a new folder outside the inputs, and the reports hold statistics and metadata only, not rows or coordinates of individual features.

### Spatial QA agent

`scripts/spatial_qa.py` checks the layers against each other: project boundary, strata, plots and layers the project should not overlap. A second layer reads each finding and decides whether the fix is unambiguous or needs a person.

```mermaid
flowchart LR
    L[(Boundary, strata,<br/>plots, exclusion layers)] --> K[Checks<br/>one interface each,<br/>vectorized over the layer]
    K --> F[Findings<br/>code, severity, FID,<br/>location, values]
    F --> A{Agent:<br/>is the fix<br/>unambiguous?}
    A -- yes --> X[Corrected copy<br/>with --aplicar]
    A -- no --> H[Human review queue<br/>with the reason]
    A -- info --> N[Noted]
    X --> R[Change log, findings layer,<br/>PDF with map]
    H --> R
    N --> R
```

Only two fixes are automatic, and always on a copy: longitude and latitude swapped (the swapped point falls inside the area), and `make_valid` repairs that keep the geometry type and change the area by less than 0.1 %. Overlaps, plots outside or on the boundary, a stratum that differs from the declared one and overlaps with a protected area all go to review, because the data alone cannot say which side is wrong. Rules and codes are in [`references/spatial-qa.md`](references/spatial-qa.md).

The PDF report has a findings table coloured by severity, a numbered location map and a key that marks every block as automatic data [A], generic text [G] or a part the reviewer has to complete [M].

[![Sample spatial QA report, first two pages](demo/informe_qa_preview.png)](demo/informe_qa_ejemplo.pdf)

## What it checks

| Option | Check |
|---|---|
| (always) | Inventory of files, CRS, null, empty, invalid and duplicated geometries, polygon areas (geodesic for geographic CRS), table structure |
| `--check-overlaps` | Polygons that overlap inside a layer, which would count area twice |
| `--manifest` | Calculated vs. declared area per file and layer, with an explicit tolerance and the document it comes from |
| `--arcgis-evidence` | GEOS validity compared with the results of ArcGIS Check Geometry for shapefiles |
| `--formula-checks` | Constants, blanks, clipping to zero, leakage effect, monthly pro-rating and numeric literals in Excel formulas |
| `--class-area-checks` | GIS classes reconciled with Excel cells, keeping the breakdown |
| `--annual-rate-checks` | Identical annual rates with no annual loss listed in the map inventory |
| `--parameter-checks` | Values, units and periods of documented parameters against their use in Excel |
| `--soc-checks` | Soil organic carbon rebuilt from configured cohorts: carry-over, equations, factor source and unit |
| `--workbook-comparisons` | Values, formulas and cached results compared cell by cell between two workbooks |
| `--column-mapping-checks` | Labelled columns swapped against the rows of the model |
| `--workbook-structure-checks` | Links to external workbooks and sheet names cited in instructions |
| `--monitoring-period-checks` | Labels and dates against the documented monitoring period, initial baseline pro-rating and fixed zeros |
| `--reported-reduction-checks` | Figures and years extracted from a PDF against stored and rebuilt results in the workbooks |
| `--conservation-checks` | Declared conservation areas against retained classes and cover loss |

`spatial_qa.py` adds the checks between layers: CRS missing or in Web Mercator, empty, invalid and duplicated geometries, overlapping polygons, plots outside the area, on the boundary, near the edge, with swapped coordinates or in a stratum other than the declared one, and overlaps with other layers.

Each manifest format is documented in [`references/`](references). Limits: `--max-features` (20,000 per layer), `--max-rows` (3,000 per sheet or CSV), `--max-sheets` (12 per workbook); a partial read is reported and never used to state a total.

## Results on a synthetic project

The demo runs the tool on the fictional project of [carbon-geo-mcp](https://github.com/albertolozada/carbon-geo-mcp), which has eight problems planted on purpose, with a declared total of 8,000 ha.

**How well it works.**

| Planted problem | `precheck.py` | `spatial_qa.py` |
|---|---|---|
| Two strata overlap by 50 ha | Found | Found, 50.03 ha, to review |
| Two plots share the same coordinates | Found | Found, to review (the two plots have different IDs) |
| Two plots outside the strata (300 m and 800 m) | Out of scope | Both found, distance given, to review |
| A plot in a stratum other than the declared one | Out of scope | Found, to review |
| A plot 20 m from the boundary | Out of scope | Noted, 20.0 m |
| 150 ha inside a protected area | Out of scope | Found, 150.08 ha (1.9 % of the project), to review |
| Declared area of a stratum vs. map | Blocked on purpose until the overlap is resolved, because the sum of the strata (8,054 ha) is not the area of the project | Not compared: declared values belong in the `precheck.py` manifest |

Seven of the eight problems are found; the eighth is held back on purpose. None of the sample problems has an unambiguous fix, so the agent sends all six warnings to review and corrects nothing. The automatic fixes are covered by the tests: 61 tests, all passing, including deliberately broken data (a bow-tie polygon, a ring that touches itself, null and empty geometries, exact and partial duplicates, a point on the boundary, swapped coordinates, a point outside and a layer without CRS). Continuous integration runs them on Python 3.10 and 3.12.

The demos are rebuilt with `python demo/make_demo_gif.py PATH/TO/carbon-geo-mcp/data/sample` and `python demo/make_report_preview.py PATH/TO/carbon-geo-mcp/data/sample`.

## Limitations

1. An area comparison only makes sense when both sides describe the same thing: same clipping, exclusions, years, classes, datum and units.
2. Planar areas in unsuitable CRS, Web Mercator (EPSG:3857) above all, can be heavily distorted. A computed number is not a validated number.
3. Overlapping polygons can be counted twice: the sum of areas is not the area of the union.
4. A partial read is never used to state a total.
5. A warning is a technical signal, not an audit finding or a statement of conformity with any standard.
6. Excel formulas are not recalculated: cached values are read. Complex templates are not forced into a flat table; only their structure is recorded unless a specific check is configured.
7. `spatial_qa.py` outputs do contain FIDs and locations of individual features, because a case cannot be reviewed without them. Treat them as confidentially as the inputs.
8. A plot on the boundary or outside the area can be right if the boundary is wrong. The agent never moves a point except to undo a swap of longitude and latitude.
9. The tool and its reports are in Spanish.

## Install and run

Python 3.10 or later with geopandas, fiona, shapely 2, pyproj and rasterio for GIS data, openpyxl for Excel, PyMuPDF for PDF checks, and matplotlib and ReportLab for the spatial QA report (`pip install -r requirements.txt`). CSV uses the standard library. Do not upgrade the libraries of a QGIS installation to run it.

```bash
python scripts/precheck.py "PROJECT/GIS" --out "QA/run_01"
python scripts/precheck.py "PROJECT/layer.gpkg" --manifest "references/area_manifest.example.json" --out "QA/run_02"
python scripts/spatial_qa.py --area "PROJECT/boundary.gpkg" --strata "PROJECT/strata.gpkg" --stratum-field stratum \
    --points "PROJECT/plots.gpkg" --other "PROJECT/protected_area.gpkg" --pdf --aplicar --out "QA/spatial_01"
python -m unittest discover -s tests -v
```

`precheck.py` writes `report.json` (full structure, metrics and issues), `report.md` (readable summary with limitations) and `issues.csv` (one row per issue). `spatial_qa.py` writes `hallazgos.csv`, `registro_cambios.csv`, `revision_humana.csv`, `hallazgos.gpkg`, `resumen.json` and, on request, `informe_qa.pdf`, `mapa_hallazgos.png` and corrected copies in `corregidas/`.

## Repository structure

```
├── scripts/     precheck.py, spatial_qa.py (checks, agent, PDF) and one module per optional check
├── references/  manifest formats, spatial QA rules and interpretation guide
├── tests/       unit tests with synthetic and deliberately broken files
├── demo/        animation, sample PDF report and the scripts that build them
├── .github/     continuous integration
├── SKILL.md     instructions to run it from an AI assistant
├── CHANGELOG.md
└── LICENSE
```

## Resumen en español

Controles previos, reproducibles y de solo lectura sobre las capas SIG, libros Excel e informes PDF de un proyecto de carbono: CRS, geometrías, áreas declaradas frente a calculadas, fórmulas, parámetros, periodos de monitoreo y reducciones reportadas. Señala qué revisar, bloquea las comparaciones que no son comparables y nunca modifica los archivos de entrada. `spatial_qa.py` cruza las capas entre sí (límite, estratos, parcelas y áreas de exclusión), propone correcciones y solo aplica, en una copia, las que no admiten otra explicación; el resto va a una cola de revisión humana con su motivo. El informe PDF distingue datos automáticos, texto genérico y apartados que completa el revisor. Una señal técnica no es un hallazgo de auditoría. Los informes se generan en español.

## Author

Alberto Lozada Silva, forestry engineer and carbon project auditor.
Portfolio: [albertolozada.github.io](https://albertolozada.github.io) · [LinkedIn](https://www.linkedin.com/in/alberto-lozada-silva/)

## Changelog

See [CHANGELOG.md](CHANGELOG.md). Current version: 0.2.0.

## Licence

Code under the [MIT License](LICENSE).
