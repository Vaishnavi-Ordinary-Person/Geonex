# GeoNex · Phase 9 environmental reports

## Install on Windows

1. Finish any analysis and press Ctrl+C in the running server window.
2. Use your existing Phase 8 project. Back up any personal edits to the four files listed below. In Extract All choose `D:\geocruxai` as the destination and allow file replacement. Do not add a second GeoNex-Phase9 folder.
3. Check that `D:\geocruxai\backend\environment_report.py` exists.
4. Start the server from PowerShell and keep the terminal open.

```powershell
Set-Location D:\geocruxai
.\Start-GeoNex.cmd
```

The launcher installs ReportLab in your current virtual environment if needed. That installation needs an internet connection. Report generation uses local data and bundled fonts. It needs no API key and sends no imagery to a language model.

Open [Environmental reports](http://127.0.0.1:8765/dashboard/reports/) and select the run by date and ID. Verify the location. Click **Download PDF**. To start a comparison, open [Dashboard](http://127.0.0.1:8765/dashboard/) and use **New analysis**. Press Ctrl+Shift+R on older dashboard and explorer tabs after upgrading.

## Choose the report

- **Dashboard → Full report** opens the report screen for the current run. Click a dashboard hotspot first to highlight that patch. **Export → Environmental report · PDF** downloads the file directly. Dashboard links use the default impact weights.
- **Hotspot explorer → Export** carries the selected patch and the applied weight settings to **Read report and answers** or **Environmental report · PDF**. Size and class filters never change the underlying totals. If no patch is selected, the report highlights the largest one by area. Opening another run resets weights to defaults.
- **Questions about this run** has seven predefined questions. The answers use the saved pixels, detector settings, impact weights and reference labels. This is a local, rule-based summary. **Original interactive report** retains the HTML from detection. Use **Report data JSON** to inspect the calculations and **Change map PNG** to save the image.

## Read the three pages

1. Both acquisition dates, center, usable area, flagged hectares, impact score, paired imagery and the complete class table. Area is measured on the saved equal-area grid. The usable denominator excludes cells that failed either observation.
2. A classified change map, selected or largest patch, measured evidence, paired crops, and up to five largest patches by area. This includes all patches retained during detection, even those smaller than the explorer's display minimum. The white box spans the patch and can include other pixels. Measurements use only the patch. The map and class colours use the same conventions as the dashboard.
3. Requested and effective impact weights, contribution of each component, reference validation if available, source scene IDs, grid and thresholds. Percentages use unrounded values for calculations. Missing baselines are excluded and other weights rescaled. If no weighted evidence remains, the score is unavailable. It is a custom review priority. It cannot establish environmental damage.

The report checks the latest validation against its stored reference PNG before showing scores. A missing or inconsistent reference results in unavailable metrics. Sample results apply only to the labeled cells. Accuracy depends on independent and representative reference observations. Thin clouds, haze, seasonal variation and misalignment can cause misleading detections even at high usable coverage.

## Local service

`GET /api/results/{key}/brief` returns observations and answers as JSON. `GET /api/results/{key}/export/pdf` renders a PDF on demand. Both accept optional `weights=35,25,20,20` and `patch=<numeric ID>`. The weights refer to vegetation loss, water loss, possible built-up gain and all flagged area. They must total 100. Use a patch ID from the same run. Existing HTML, PNG, CSV, GeoTIFF, GeoJSON and validation downloads remain available.

This upgrade replaces `Start-GeoNex.cmd`, `backend\main.py`, `web\phase5\dashboard\dashboard.js` and `web\phase5\dashboard\impact\impact.js`. It adds the reporting code, a local web page, Inter fonts with their license and an offline check. It contains no data directories or virtual environments.

## Troubleshooting

- For a 404, confirm the extraction location and stop any older GeoNex server using port 8765. Start the new launcher, then reload the browser.
- If ReportLab was not installed, use `.\.venv\Scripts\python.exe -m pip install "reportlab>=4.2,<5"` from the project root and restart.
- If the saved grids or previews disagree, reopen the saved pair and reanalyse it. Keep the original files for comparison.
- Optional check from the project folder after one completed analysis.

```powershell
.\.venv\Scripts\python.exe checks\check_report.py
```

The check renders the latest analysis in memory and leaves the saved files unchanged.
