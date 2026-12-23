# GeoNex · Phase 5

This is an upgrade for the existing Phase 1–4 Windows project. Extract the ZIP into the folder that contains .venv, backend, web and data. Start-GeoNex.cmd belongs beside backend. The three existing scripts in backend must be download_pair.py, preprocess.py and detect.py. Keep the old web/index.html and web/catalog.js. They still work on the old static server.

## Start

Run Start-GeoNex.cmd from your project root. On first use the launcher installs FastAPI, Uvicorn and Pydantic 2 into the existing virtual environment if necessary. Wait for application startup, then open http://127.0.0.1:8765/ in your browser. Leave that terminal open. Ctrl+C stops the server.

Alternatively run these PowerShell commands from your existing project root.

```powershell
.\.venv\Scripts\python.exe -m pip install --timeout 120 "fastapi>=0.115,<1" "uvicorn>=0.30,<1" "pydantic>=2,<3"
.\.venv\Scripts\python.exe -u backend\main.py
```

The new page and API share port 8765. No separate static server, API key, public IP or Node installation is required. The old port 5500 does not serve this page.

## Run

- From map: select a point or type latitude and longitude. Use two different months. Find scenes, select a pair and run analysis. The dates are UTC acquisition dates. Search returns up to 50 scenes in each month, filtered for shared tiles. Full-scene cloud estimates do not guarantee a clear local crop. Try different months or move the center if there is no compatible pair.
- Import pair.json: the browser reads your Phase 1 JSON. The local API rechecks IDs and coordinates with Earth Search. It does not use the file's supplied download URLs.
- Saved pair: select a previously processed Phase 3 pair. This skips download and calibration. Adjust settings and run again without changing old results.
- Saved runs: view any completed Phase 4 or Phase 5 run. The server reads data/results/run_*/stats.json on disk. Use Before, After and Changes on the map. Select a category to isolate it. Open full report gives the original comparison slider and index maps. Export files includes the alignment check and analysis rasters.

The screen uses OpenStreetMap for geographic context. Analysis uses real 5 km Sentinel-2 crops on a common 20 m equal-area grid. Only display layers are reprojected to Web Mercator. Inputs and results are saved under data/raw, data/processed and data/results. Job records are under data/jobs. Refreshing the same tab resumes polling while the server runs. Restarting the process interrupts unfinished jobs. Completed results remain available. Progress is by processing stage. Only one job runs at once.

## Local API

See http://127.0.0.1:8765/docs for the interactive schema. Use one local server process. The API has no authentication. Keep the loopback binding and use trusted local files. New searches send the selected point and month windows to Earth Search. Raster downloads use AWS. Map tiles are requested directly from OpenStreetMap. Saved-pair computations and previously saved report files work without new imagery downloads.

- POST /api/search accepts JSON such as {"lat":12.9716,"lon":77.5946,"before":"2024-01","after":"2025-01"}.
- POST /api/inspect accepts the Phase 1 JSON body and rechecks the catalog. Recent search IDs stay in memory until the server restarts or 10 more successful searches are run.
- POST /api/analyze accepts {"search_id":"...","choice":0} or {"processed":"pair_..."}. Both accept thresholds (ndvi, mndwi, ndbi, rgb, ssim, min_pixels) and an optional roi array [west,south,east,north] in WGS84 degrees. The rectangle is clipped to the 5 km crop. ROI selection through this API requires the original Phase 2 audit. Map searches always use the fixed 5 km selection.
- GET /api/jobs/{id} gives stage, progress, status, error or run_id. GET /api/history lists local pairs and runs.
- GET /api/results/{id} accepts a job ID or run ID. It returns statistics, warnings and up to ten connected candidate patches ranked by pixel count with at least 16 pixels per patch. The report, bounds, layer/{before|after|changes} and export/{format} subroutes provide the result files. The returned exports list contains format keys. Label 255 is excluded.
- POST /api/results/{id}/validate accepts a binary grayscale PNG body with Content-Type image/png on the exact analysis grid. Use values 0 (stable), 1 (changed), 255 (ignore). Each submission is saved separately. Results and export/validation show the latest scores. The static Phase 4 report is unchanged. Reference representativeness cannot be verified automatically.

Results are candidate signals. Check alignment, season and cloud coverage. Uncertain and appearance-only pixels count toward the total flagged area. Do not treat usable coverage as accuracy. The optional validation endpoint needs independent labels.
