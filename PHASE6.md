# GeoNex · Phase 6 dashboard

## Install on Windows

Keep the working Phase 5 server running. In Extract All, set the destination to `D:\geocruxai`. You should see `D:\geocruxai\web\phase5\dashboard\index.html`. This ZIP only adds the dashboard folder and this guide. It uses your existing FastAPI server, Phase 5 vendor files, satellite imagery and results. No new packages or API keys are needed.

Open [the dashboard](http://127.0.0.1:8765/dashboard/) in your browser. Bookmark it. [The original Phase 5 page](http://127.0.0.1:8765/) remains available.

If the server is stopped, start it in a PowerShell terminal and leave it running.

```powershell
Set-Location D:\geocruxai
.\Start-GeoNex.cmd
```

If the browser shows a 404, check that the ZIP did not create an extra GeoNex-Phase6 folder inside the project. The dashboard needs to be directly inside web\phase5. Use the server URL to open it.

## Explore an analysis

- The newest completed analysis opens automatically. Use **Saved runs** to reopen a specific result. If there are no results, select a point or enter coordinates and choose two months. **Find scenes** lists the available Sentinel-2 pairs. Pick a pair and click **Run analysis**. **Saved pair** reuses processed images. You can also import a Phase 1 pair.json.
- In **Compare**, drag the center divider to reveal each observation. Arrow keys work when the divider has focus. Double-click it to recenter. The dates are the actual acquisition dates in UTC.
- Click **Changes** for the overlay on the later date. Select a category in the chart or list to isolate it. **Show all** removes the filter. Filters and opacity affect the view only. The summary, report and downloads cover the entire analysed selection. Use the unit picker for hectares, km², acres or pixels.
- Click **Draw region** or the dashed square on the map. Drag a box or tap opposite corners over the satellite image. The displayed dimensions are approximate. Click **Analyse region** to save a new result. **Analyse full crop** processes the original pair again using the current settings. Older runs remain in Saved runs.
- Adjust **Sensitivity** or **Edit thresholds** and click **Reanalyse**. Each preset replaces the thresholds and restores the 4-pixel minimum. The map and totals continue to show the last finished run until recalculation completes.
- Choose a **Hotspot** to zoom to the center of a patch and highlight its category. **Compare** shows the same area on both dates. **Reset view** restores the full map and all categories. Patches use eight-neighbour connectivity and at least 16 same-category pixels. Only the ten largest patches are listed. Smaller detections can still contribute to the totals.
- **Data quality → Details** includes warnings and an alignment check. **Validation** displays existing reference metrics when available. Independent labels are needed for accuracy estimates. **Full report** and **Export** open real files from the active run.

## Scope and interpretation

New analyses download a 5 km × 5 km crop from Sentinel-2 L2A where the requested months have compatible imagery. Earth Search receives the location and dates. Imagery comes from AWS and the basemap from OpenStreetMap. Internet access is needed for new scenes and street tiles. Analysis and reports run locally.

A region is a rectangle within the existing crop. It needs the Phase 2 audit file and saved pair. The server counts valid 20 m pixel centers in the selected box on an equal-area grid. The map uses Web Mercator for display only. Zooming does not add detail. Masked pixels and areas outside the crop show the basemap. A narrow region may contain no usable pixels. If that happens, try a wider box within the imagery.

Flagged pixels are candidates. They include uncertain and appearance-only signals. Clouds, shadows, seasonal differences and registration can alter the results. Usable coverage measures the share of the footprint that passed screening on both dates. It cannot establish accuracy. Changing thresholds changes the decision rules. Check stable features and use independent evidence before drawing conclusions.
