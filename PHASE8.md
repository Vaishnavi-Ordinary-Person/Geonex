# GeoNex · Phase 8 hotspot explorer

## Install on Windows

1. Wait for any current analysis to finish. Press Ctrl+C in the server terminal.
2. Use the existing Phase 7 project that contains `backend\reference_validation.py` and `web\phase5\dashboard\index.html`. Back up any personal edits to `Start-GeoNex.cmd`, `backend\main.py` and `web\phase5\dashboard\dashboard.js`.
3. Extract the ZIP directly into `D:\geocruxai` and allow those three files to be replaced. Check for `D:\geocruxai\backend\impact_engine.py`. The ZIP contains no saved runs, imagery or virtual environment.
4. In PowerShell run both commands and leave the terminal open.

```powershell
Set-Location D:\geocruxai
.\Start-GeoNex.cmd
```

The launcher installs SciPy and Shapely in the existing virtual environment if needed. The first install requires internet access. There is no new API key. Satellite measurements use the saved local grids. OpenStreetMap provides optional online background tiles.

5. Open [Hotspot explorer](http://127.0.0.1:8765/dashboard/impact/). Alternatively, refresh the [dashboard](http://127.0.0.1:8765/dashboard/) with Ctrl+Shift+R and click **Explore impact**. If you selected a dashboard hotspot, the same button reads **Inspect this hotspot**.

## Inspect one detection

- Select a saved run by acquisition dates and ID. Check the center coordinates and usable coverage. Open **Evidence checks** to review the scene pair, registration, masking, spectral bands, same-image control and reference labels. Shared grid metadata alone cannot establish accurate registration. Inspect stable landmarks in the alignment download.
- Click a hotspot in the list or on the map. Switch between **Before** and **After**. Toggle **Hotspots** to see the imagery unobstructed. The highlighted polygon follows the classified cells. The image crops include surrounding context. The means only include the patch itself. **All measurements** shows additional evidence and links to both crops.
- **Min. pixels** starts at 16, equivalent to 0.64 ha on a 20 m grid. Set it to 1 to see every patch retained by the detector. An empty selection can mean that the size or category filter removed all matches. The whole-region score and totals stay fixed when filtering.
- **Adjust sensitivity** opens the saved run on the dashboard. Change the slider, press **Reanalyse**, then choose **Explore impact** to inspect the new result. Reanalysis uses cached aligned imagery and saves a separate run. It requires the original processed files.

## Ranking and scoring

The explorer groups pixels of the same class that share a side or corner. Areas come from the original equal-area grid. **Area + signal** ranks by hectares × (1 + intensity). Intensity is the magnitude of the mean signed index change divided by two and capped at one. Appearance-only patches use normalized mean RGB difference. Uncertain patches receive no bonus. This ranking is a review aid. **Area** sorts by pixel count. The dashboard still lists only the ten largest qualifying patches by area.

**Impact score** opens the calculation. Edit the percentages so they total 100 and click **Apply weights**. The current URL retains the chosen settings. Switching runs starts with defaults.

| Component | Fraction | Default weight |
| --- | --- | --- |
| Vegetation loss | Vegetation loss pixels / usable cells with earlier NDVI above 0.30 | 35% |
| Water loss | Water loss pixels / usable cells with earlier MNDWI above zero | 25% |
| Possible built-up gain | Possible built-up gain pixels / usable cells | 20% |
| All flagged area | All flagged pixels / usable cells | 20% |

Each fraction is bounded between zero and one and multiplied by its applied percentage. The score is the sum of those points. A zero baseline or an unavailable index excludes that component. Remaining weights are rescaled to total 100%. If no available term carries weight, the score is unavailable. The broad flagged term includes uncertain and appearance-only signals and also counts the first three categories.

The bands use unrounded scores. Minimal covers 0 through 20, Low above 20 through 40, Moderate above 40 through 60, High above 60 through 80 and Critical above 80. These are custom priorities for review. The score cannot establish environmental damage, legal status or detection accuracy. Clouds, haze, seasonal variation, shadows and alignment errors can generate misleading signals. Use independent reference observations. Compare runs only when coverage, timing, thresholds and applied weights are comparable.

## Export

**Export** saves a JSON summary for the whole region with the selected patch and score settings. GeoJSON and CSV contain the filtered patches ordered by area plus signal. The GeoTIFF is the full saved detection mask, including excluded cells marked 255. GeoJSON uses WGS84 longitude and latitude. The CSV includes centroid coordinates and zero-based image bounds with exclusive end coordinates. A centroid can fall outside an irregular patch. Empty filters still yield a valid empty feature collection and CSV headers.

## Troubleshooting

- If you get a 404, check the extraction path, restart the updated launcher, then hard refresh the dashboard. An extra folder named GeoNex-Phase8 inside the project prevents the upgrade from loading.
- If saved evidence files are incomplete or the grids disagree, use **Saved pair** to run detection again with the original processed imagery.
- Run the optional offline formula and polygon checks from the project root after installing the dependencies.

```powershell
.\.venv\Scripts\python.exe checks\check_impact.py
```
