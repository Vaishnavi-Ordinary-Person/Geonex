# GeoNex

**Local Sentinel-2 change detection and environmental reporting for Windows.**

GeoNex is a self-hosted web application that compares two Sentinel-2 satellite scenes of the
same 5 km area at two different dates, flags candidate environmental change on a common
equal-area grid, ranks the connected hotspots, scores a review priority, and renders a
three-page environmental report. Everything runs on your own machine over loopback — no API
keys, no cloud account and no data leaves the box.

> GeoNex output is a set of **candidate signals for expert review**. It is not proof of
> environmental damage, legal status or survey-grade accuracy. See [Disclaimer](#disclaimer).

---

## Table of contents

- [What it does](#what-it-does)
- [Key features](#key-features)
- [How it works](#how-it-works)
- [Screens](#screens)
- [Technology](#technology)
- [Getting started](#getting-started)
- [Deployment](#deployment)
- [HTTP API](#http-api)
- [Project layout](#project-layout)
- [Verification](#verification)
- [Project phases](#project-phases)
- [Design notes and limits](#design-notes-and-limits)
- [Disclaimer](#disclaimer)
- [Third-party assets](#third-party-assets)

---

## What it does

1. **Find imagery.** Pick a point on the map or enter coordinates, choose two months, and
   GeoNex searches [Earth Search](https://earth-search.aws.element84.com/v1) for matching
   Sentinel-2 L2A scenes.
2. **Compare.** It downloads a 5 km crop for each date, calibrates and reprojects both to a
   shared 20 m equal-area grid, and keeps aligned, comparable rasters.
3. **Detect change.** Spectral indices (NDVI, NDWI, MNDWI, NDBI), RGB difference and an SSIM
   structural check are combined into a change mask, then grouped into connected candidate
   patches (hotspots).
4. **Score impact.** A weighted review-priority score highlights where flagged change is most
   concentrated, with configurable weights for vegetation loss, water loss, possible built-up
   gain and total flagged area.
5. **Report.** A three-page PDF answers seven standard questions, lists the class table and
   largest patches, shows paired crops and provenance, and records the applied weights.
6. **Validate.** A reviewer labels pixels on the exact analysis grid as stable / changed /
   ignore, and GeoNex compares those labels with the detector to report independent metrics.

## Key features

- **End-to-end pipeline** in one local service: search, download, preprocess, detect, score,
  report and validate.
- **Interactive viewer** with a before/after slider, per-class change maps and export of every
  raster and vector artifact.
- **Hotspot explorer** for inspecting ranked patches with side-by-side crops and measured
  evidence.
- **Environmental reports** as a downloadable, self-contained three-page PDF with bundled fonts.
- **Reference validation** with a reviewer workflow that stays blind to the detector output and
  reports sample metrics only for the labeled cells.
- **Local and private** — bound to `127.0.0.1`, no authentication, no telemetry and no API keys.
- **Offline after download** — saved pairs, saved runs and reports work without new imagery.
- **Verifiable** — four offline checks cover the scoring math, the validation math, the PDF
  report and the full HTTP surface.

## How it works

```
  coordinates + two months
            │
            ▼
   ┌─────────────────┐   Earth Search / AWS   ┌──────────────────┐
   │  download_pair  │◄──────────────────────►│  Sentinel-2 L2A  │
   └─────────────────┘                        └──────────────────┘
            │ 5 km crop, per date
            ▼
   ┌─────────────────┐   align + calibrate
   │   preprocess    │  (shared 20 m equal-area grid)
   └─────────────────┘
            │ before.tif / after.tif
            ▼
   ┌─────────────────┐   indices (NDVI/NDWI/MNDWI/NDBI)
   │     detect      │ + RGB diff + SSIM  →  change mask & patches
   └─────────────────┘
            │ stats.json + rasters
            ▼
   ┌─────────────────┐   weighted priority, hotspots, evidence
   │  impact_engine  │  (SciPy / Shapely)
   └─────────────────┘
            │
            ├──────────────► ┌──────────────────────┐
            │                │  environment_report  │  three-page PDF + JSON
            │                └──────────────────────┘
            │
            └──────────────► ┌──────────────────────┐
                             │ reference_validation │  reviewer labels vs detector
                             └──────────────────────┘
```

A single background worker processes one analysis at a time; progress is reported by stage.
Raster downloads use AWS and map tiles use OpenStreetMap; saved-pair work needs no network.

## Screens

| Page | URL | Purpose |
| --- | --- | --- |
| Viewer | `/` | Map search, pair selection, analysis, before/after/changes layers, exports |
| Dashboard | `/dashboard/` | Run overview, statistics, hotspots and report launch |
| Hotspot explorer | `/dashboard/impact/` | Ranked patches, evidence, weights, impact exports |
| Reports | `/dashboard/reports/` | Environmental PDF, seven answers, report data JSON |
| Validation | `/dashboard/validate/` | Blind pixel labeling and metric review |

## Technology

- **Backend:** Python 3.12, FastAPI, Uvicorn, Pydantic v2
- **Geospatial & imaging:** rasterio, NumPy, Pillow
- **Analysis:** SciPy, Shapely
- **Reporting:** ReportLab (bundled Inter fonts)
- **Frontend:** dependency-light HTML/CSS/JS with Leaflet and Lucide vendored locally
- **Imagery:** Copernicus Sentinel-2 L2A via Earth Search (AWS Open Data)

## Getting started

**Requirements:** Windows, Python 3.12 with the project virtual environment, and internet
access for the first run (to install any missing packages and to download imagery).

```powershell
Set-Location D:\geocruxai
.\Start-GeoNex.cmd
```

The launcher creates the runtime data folders, installs any missing packages into `.venv`, and
starts the server on `http://127.0.0.1:8765/`. Leave the terminal open; `Ctrl+C` stops it.

Prefer to run it manually?

```powershell
Set-Location D:\geocruxai
.\.venv\Scripts\python.exe -m pip install --timeout 120 `
  "fastapi>=0.115,<1" "uvicorn>=0.30,<1" "pydantic>=2,<3" `
  "numpy" "rasterio" "pillow" "shapely" "scipy" "reportlab>=4.2,<5"
.\.venv\Scripts\python.exe -u backend\main.py
```

Then open <http://127.0.0.1:8765/dashboard/> and run **New analysis**. The interactive API
schema is at <http://127.0.0.1:8765/docs>.

## Deployment

GeoNex is a standard Python 3.12 web app, so it runs anywhere Python runs — a git-connected
platform, a container, or another machine on your LAN. Three environment variables control how
it listens (all optional; local defaults are unchanged):

| Variable | Default | Purpose |
| --- | --- | --- |
| `GEONEX_HOST` | `127.0.0.1` | Bind address. Set `0.0.0.0` to accept connections from outside the box |
| `GEONEX_PORT` | `PORT`, else `8765` | Listen port (a platform-injected `PORT` is picked up automatically) |
| `GEONEX_ALLOWED_HOSTS` | `localhost,127.0.0.1,testserver` | Comma-separated `Host` allowlist; use `*` for any |

### Option A — Git-connected host (Render, Railway, Fly, Koyeb)

The repo ships [requirements.txt](requirements.txt), a [Procfile](Procfile) and a
[render.yaml](render.yaml) blueprint. On Render:

1. Push this repo to GitHub (if you are reading it there, it already is).
2. In Render choose **New → Blueprint**, select the repo and apply. Render runs
   `pip install -r requirements.txt` and starts `python backend/main.py` on the injected
   `$PORT`, bound to `0.0.0.0` with `GEONEX_ALLOWED_HOSTS=*` (both preset in `render.yaml`).
3. Open the generated `https://<name>.onrender.com` URL; `/dashboard/` is the entry point.

Railway, Fly and Koyeb read the same start command. Set the three variables by hand if the
platform does not use blueprints.

### Option B — Docker (self-hosting)

A [Dockerfile](Dockerfile) and [docker-compose.yml](docker-compose.yml) are included:

```powershell
docker compose up --build
```

The container serves `http://localhost:8765/` and mounts `./data` so saved pairs and runs
persist between restarts.

### Hosted-run notes

- **Ephemeral disk.** Free tiers reset the filesystem on each deploy. Searches, saved pairs and
  runs live in `data/`; attach a persistent disk or object storage to keep them. The committed
  `data/` seeds a fresh instance with the sample run.
- **Outbound internet is required** — the pipeline pulls imagery from Earth Search (AWS) and
  map tiles from OpenStreetMap.
- **No authentication.** Anyone with a public URL can use it. Put a reverse-proxy login or the
  platform's password protection in front before sharing it widely.

## HTTP API

All routes are served by the local process on `127.0.0.1:8765`. There is no authentication;
keep the loopback binding and use trusted local files.

| Method | Route | Description |
| --- | --- | --- |
| `POST` | `/api/search` | Find Sentinel-2 scene pairs by `lat`, `lon`, `before`, `after` |
| `POST` | `/api/inspect` | Re-check an imported `pair.json` against the catalog |
| `POST` | `/api/analyze` | Queue an analysis from a search result or a saved pair (202) |
| `GET` | `/api/jobs/{id}` | Job stage, progress, status, error and resulting run id |
| `GET` | `/api/history` | Saved processed pairs and completed runs |
| `GET` | `/api/review` | Runs available for reference validation |
| `GET` | `/api/results/{key}` | Statistics, warnings, hotspots and the export list |
| `GET` | `/api/results/{key}/report` | Original interactive HTML report |
| `GET` | `/api/results/{key}/bounds` | Map bounds as a 2×2 corner list |
| `GET` | `/api/results/{key}/layer/{layer}` | `before`, `after` or `changes` PNG, optional class filter |
| `GET` | `/api/results/{key}/export/{fmt}` | csv, json, html, tif, png, ndvi, ndwi, mndwi, ndbi, evidence, labels, alignment, before, after, overlay, pdf |
| `GET` | `/api/results/{key}/brief` | Seven answers, class table and hotspot focus (`weights`, `patch`) |
| `GET` | `/api/results/{key}/impact` | Weighted review-priority score and components |
| `GET` | `/api/results/{key}/hotspots` | Hotspots as a GeoJSON `FeatureCollection` |
| `GET` | `/api/results/{key}/impact/export/{geojson\|csv}` | Hotspot vectors |
| `GET` | `/api/results/{key}/impact/crop/{patch}/{side}.png` | Patch crop for `before` or `after` |
| `GET` | `/api/results/{key}/review` | Validation grid dimensions and valid mask |
| `POST` | `/api/results/{key}/validate` | Score a reference PNG (0 stable / 1 changed / 255 ignore) |
| `POST` | `/api/results/{key}/review/png` | Render a selection draft as PNG (no save) |
| `POST` | `/api/results/{key}/review/score` | Save a reviewer submission and metrics |
| `POST` | `/api/results/{key}/review/import` | Screen a PNG against the grid without saving |

## Project layout

```
geocruxai/
├─ Start-GeoNex.cmd            # launcher: data folders + deps + server
├─ requirements.txt            # pinned runtime dependencies
├─ Procfile / render.yaml      # git-connected host start command and blueprint
├─ Dockerfile / docker-compose.yml  # container self-hosting
├─ backend/
│  ├─ main.py                  # FastAPI app, job pipeline and all routes
│  ├─ download_pair.py         # Earth Search lookup + AWS scene download
│  ├─ preprocess.py            # calibration + alignment to a shared grid
│  ├─ detect.py                # index/RGB/SSIM change detection, patches
│  ├─ impact_engine.py         # priority score, hotspots, evidence, crops
│  ├─ reference_validation.py  # reviewer labels vs detector metrics
│  ├─ environment_report.py    # three-page PDF and report JSON
│  └─ fonts/                   # bundled Inter font + license
├─ web/phase5/                 # viewer, dashboard, hotspot, reports, validate
├─ checks/                     # offline verification scripts
└─ data/                       # raw / processed / results / jobs (generated)
```

## Verification

Run the four offline checks from the project root after at least one completed analysis.

```powershell
.\.venv\Scripts\python.exe checks\check_impact.py       # scoring + geometry math
.\.venv\Scripts\python.exe checks\check_validation.py   # validation math + grid rules
.\.venv\Scripts\python.exe checks\check_report.py       # renders one three-page PDF in memory
.\.venv\Scripts\python.exe checks\check_integration.py  # boots the API end to end
```

The checks need no internet and install nothing. `check_integration.py` starts the real server
in-process, exercises the whole HTTP surface against your saved runs, and removes any temporary
reference it writes, so saved runs are left unchanged.

## Project phases

GeoNex was built and delivered in reviewable phases.

| Phase | Focus |
| --- | --- |
| 5 | FastAPI service, viewer, map analysis and export |
| 6 | Dashboard |
| 7 | Reference validation and reviewer workflow |
| 8 | Hotspot explorer and impact scoring |
| 9 | Three-page environmental reports |
| 10 | End-to-end integration check and final packaging |

## Design notes and limits

- **Single writer, single project.** One background worker per process; restarting interrupts
  unfinished jobs, while completed results remain available.
- **Local only.** Loopback binding, no authentication, `TrustedHost` allow-listing and a
  same-origin guard on writes. Keep it on a trusted machine.
- **Equal-area grid.** Areas are measured on the saved grid, and the usable denominator excludes
  cells that failed either observation. Thin cloud, haze, seasonal variation and misalignment can
  cause misleading detections even at high usable coverage.
- **Human in the loop.** Validation metrics apply only to the labeled cells; reference
  representativeness cannot be verified automatically.

## Disclaimer

GeoNex results are **candidate signals for review**, not proof of environmental damage, legal
status or accuracy. Uncertain and appearance-only pixels count toward the flagged total. Always
check alignment, season and cloud coverage, and treat the score as a custom review priority only.

## Third-party assets

Bundled and vendored where the app can run offline. Their licenses are included alongside them:

- **Leaflet** — BSD-2-Clause ([`web/phase5/vendor/leaflet-license.txt`](web/phase5/vendor/leaflet-license.txt))
- **Lucide** — ISC ([`web/phase5/vendor/lucide-license.txt`](web/phase5/vendor/lucide-license.txt))
- **Inter** — SIL Open Font License ([`web/phase5/vendor/inter-license.txt`](web/phase5/vendor/inter-license.txt), [`backend/fonts`](backend/fonts))

Imagery is Copernicus Sentinel-2, accessed through Earth Search on AWS Open Data. Map tiles come
from OpenStreetMap.
