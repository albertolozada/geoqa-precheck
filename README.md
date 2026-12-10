# geoqa-precheck

**Read-only, reproducible pre-checks of the GIS layers, Excel workbooks and PDF reports delivered for a carbon project. It flags what deserves a closer look and refuses to compare what is not comparable.**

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

Each manifest format is documented in [`references/`](references). Limits: `--max-features` (20,000 per layer), `--max-rows` (3,000 per sheet or CSV), `--max-sheets` (12 per workbook); a partial read is reported and never used to state a total.

## Results on a synthetic project

The demo runs the tool on the fictional project of [carbon-geo-mcp](https://github.com/albertolozada/carbon-geo-mcp), which has eight problems planted on purpose, with a declared total of 8,000 ha.

**How well it works.**

| Planted problem | Result |
|---|---|
| Two strata overlap by 50 ha | Found (`OVERLAPPING_POLYGONS`) |
| Two plots share the same coordinates | Found (`DUPLICATE_GEOMETRY`) |
| Declared area vs. map | Not compared, on purpose: the comparison is blocked until the overlap is resolved, because the sum of the strata (8,054 ha) is not the area of the project |
| Overlap with a protected area, plots outside the strata, in the wrong stratum or near the boundary (5 problems) | Not found: checks between two layers are out of scope; [carbon-geo-mcp](https://github.com/albertolozada/carbon-geo-mcp) covers them |
| Automated tests | 49 tests, all passing |

The demo is rebuilt with `python demo/make_demo_gif.py PATH/TO/carbon-geo-mcp/data/sample`.

## Limitations

1. An area comparison only makes sense when both sides describe the same thing: same clipping, exclusions, years, classes, datum and units.
2. Planar areas in unsuitable CRS, Web Mercator (EPSG:3857) above all, can be heavily distorted. A computed number is not a validated number.
3. Overlapping polygons can be counted twice: the sum of areas is not the area of the union.
4. A partial read is never used to state a total.
5. A warning is a technical signal, not an audit finding or a statement of conformity with any standard.
6. Excel formulas are not recalculated: cached values are read. Complex templates are not forced into a flat table; only their structure is recorded unless a specific check is configured.
7. The tool and its reports are in Spanish.

## Install and run

Python 3.10 or later with geopandas, fiona, shapely, pyproj and rasterio for GIS data, openpyxl for Excel and PyMuPDF for PDF checks. CSV uses the standard library. Do not upgrade the libraries of a QGIS installation to run it.

```bash
python scripts/precheck.py "PROJECT/GIS" --out "QA/run_01"
python scripts/precheck.py "PROJECT/layer.gpkg" --manifest "references/area_manifest.example.json" --out "QA/run_02"
python -m unittest discover -s tests -v
```

Outputs: `report.json` (full structure, metrics and issues), `report.md` (readable summary with limitations) and `issues.csv` (one row per issue).

## Repository structure

```
├── scripts/     precheck.py and one module per optional check
├── references/  manifest formats and interpretation guide
├── tests/       unit tests with synthetic files
├── demo/        script that records the animation above
├── SKILL.md     instructions to run it from an AI assistant
└── CHANGELOG.md
```

## Related work

General patterns for data inspection and validation were adapted from the public repository [anthropics/knowledge-work-plugins](https://github.com/anthropics/knowledge-work-plugins). The code and its rules are an independent implementation.

## Resumen en español

Controles previos, reproducibles y de solo lectura sobre las capas SIG, libros Excel e informes PDF de un proyecto de carbono: CRS, geometrías, áreas declaradas frente a calculadas, fórmulas, parámetros, periodos de monitoreo y reducciones reportadas. Señala qué revisar, bloquea las comparaciones que no son comparables y nunca modifica los archivos de entrada. Una señal técnica no es un hallazgo de auditoría. Los informes se generan en español.

## Author

Alberto Lozada Silva, forestry engineer and carbon project auditor.
Portfolio: [albertolozada.github.io](https://albertolozada.github.io) · [LinkedIn](https://www.linkedin.com/in/alberto-lozada-silva/)

## Changelog

See [CHANGELOG.md](CHANGELOG.md). Current version: 0.1.22.
