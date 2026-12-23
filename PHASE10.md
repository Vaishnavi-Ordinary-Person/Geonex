# GeoNex · Phase 10 integration testing and final packaging

This is the final phase. It adds one end-to-end integration check and packages the completed project. It changes no application behaviour, no saved data and no API route. Everything before this phase still applies.

Delivered in this phase:

- `checks\check_integration.py` — an end-to-end HTTP check that starts the real server in-process and exercises the whole API against your saved runs.
- `PHASE10.md` — this guide.
- `GeoNex-Phase10.zip` — the clean final package.

## Before you start

Use the existing project folder that already contains `.venv`, `backend`, `web`, `data` and `Start-GeoNex.cmd`. The integration check needs at least one completed analysis. If `data\results` is empty, start the server, open [Dashboard](http://127.0.0.1:8765/dashboard/), and run one analysis first.

The check installs nothing new. It uses the same packages the app already needs (`fastapi`, `uvicorn`, `numpy`, `rasterio`, `pillow`, `shapely`, `scipy`, `reportlab`). It needs no internet connection and no API key.

## Run the full verification

From the project root, run all four checks in order.

```powershell
Set-Location D:\geocruxai
.\.venv\Scripts\python.exe checks\check_impact.py
.\.venv\Scripts\python.exe checks\check_validation.py
.\.venv\Scripts\python.exe checks\check_report.py
.\.venv\Scripts\python.exe checks\check_integration.py
```

- `check_impact.py` runs the offline unit tests for the scoring formulas and the hotspot polygon geometry.
- `check_validation.py` replays the hand-counted reference scores, nodata exclusions, category matrix and PNG grid rules.
- `check_report.py` loads the newest saved run, verifies its totals and renders one three-page PDF in memory. Saved files stay unchanged.
- `check_integration.py` boots the running server and drives the HTTP API end to end. It prints the number of checks that passed.

Each command prints `PASS` or `Verified`, or exits with `FAIL: ...` when something is wrong.

## What the integration check covers

The check starts `backend\main.py` on a free loopback port inside the same process, then talks to it over HTTP exactly like the browser does. It verifies:

- **Discovery** — `/api/history`, `/api/review` and the run list.
- **Result payload** — `/api/results/{key}` with its statistics, layers, hotspots and advertised exports.
- **Map** — `/api/results/{key}/bounds`, and `before`, `after` and `changes` PNG layers with a category filter.
- **Files** — the stored HTML report and every entry in the run's export list (CSV, JSON, HTML, GeoTIFF, PNG, NDVI, NDWI, MNDWI, NDBI, evidence, labels, before, after, overlay, alignment).
- **Environmental report** — `/api/results/{key}/brief` with the seven answers and the category totals, a patch-specific brief, the three-page PDF from `/api/results/{key}/export/pdf`, and the rejected forms (bad weights, foreign patch).
- **Impact scoring** — `/api/results/{key}/impact` in range, custom weights, and weights that do not total 100.
- **Hotspots** — `/api/results/{key}/hotspots`, the GeoJSON and CSV exports, and the before/after patch crops.
- **Review and validation** — the review grid, a saved reference via `validate` and `review/score`, the reference listings and PNG/JSON/CSV downloads, the in-memory `review/png` draft and the `review/import` screen.
- **Error paths** — `422` for invalid searches, imports, analyses and weights; `403` for a request carrying a foreign `Origin`; `404` for unknown runs, jobs, layers, exports and patches.
- **Static pages** — `/`, `/dashboard/`, `/dashboard/reports/` and `/dashboard/impact/`.

The write endpoints save a small reference mask to the newest run and then remove it in a `finally` block. Saved runs are left unchanged, matching `check_report.py`. No imagery is downloaded and no new run is created.

## The final package

`GeoNex-Phase10.zip` contains the complete application source and every phase guide up to this one:

- `Start-GeoNex.cmd`
- `backend\` — `main.py`, `download_pair.py`, `preprocess.py`, `detect.py`, `impact_engine.py`, `reference_validation.py`, `environment_report.py`, and the bundled Inter fonts with their license.
- `web\` — the Phase 5 viewer, dashboard, hotspot explorer and reports pages with their vendor files.
- `checks\` — `check_impact.py`, `check_validation.py`, `check_report.py`, `check_integration.py`.
- `PHASE5.md` through `PHASE10.md`.

It deliberately excludes `.venv`, `.venv-1`, `data`, `__pycache__` and `*.pyc`. There is no saved imagery, no virtual environment and no result data in the ZIP, exactly like the earlier phase packages.

### Deploy from the package

To upgrade an existing project, extract `GeoNex-Phase10.zip` into `D:\geocruxai` and allow file replacement. Then start the server.

```powershell
Set-Location D:\geocruxai
.\Start-GeoNex.cmd
```

To start fresh, extract the ZIP into a new folder, then run `Start-GeoNex.cmd`. The launcher creates the runtime data folders on first start and installs any missing packages into `.venv`.

## Notes and limits

- GeoNex binds to loopback (`127.0.0.1`) with no authentication. Keep it local and use trusted files.
- A completed run is required for `check_report.py` and `check_integration.py`. Both skip nothing else on disk.
- `check_integration.py` temporarily submits a reference mask to one run and removes it afterwards. Do not run it against a run whose validation you need to keep untouched at the same moment.
- Detection results are candidate signals for review, not proof of environmental damage, legal status or accuracy.

## Troubleshooting

- If a check reports `No completed run`, finish one analysis in the dashboard first.
- If the server did not start, confirm the port is free and that `backend\main.py` and `web\phase5\index.html` exist.
- If ReportLab is missing, run `.\.venv\Scripts\python.exe -m pip install "reportlab>=4.2,<5"` from the project root and retry.
- If a run's grids disagree, reopen the saved pair and reanalyse it before running the checks again.
