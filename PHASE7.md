# GeoNex · Phase 7 validation

## Update the existing Windows app

1. Wait for any analysis to finish, then press Ctrl+C in the server window.
2. Extract the ZIP directly into `D:\geocruxai`. Allow Windows to replace `backend\main.py` and `web\phase5\dashboard\dashboard.js`. Back up any personal edits to those files first. The upgrade keeps the world map fix and adds a validation module, reviewer and checks. No data folders or packages are included.
3. Open PowerShell and run the following commands.

```powershell
Set-Location D:\geocruxai
.\Start-GeoNex.cmd
```

Open [the dashboard](http://127.0.0.1:8765/dashboard/), press Ctrl+Shift+R, open a saved run and choose **Validation → Label pixels**. Alternatively use [the review screen](http://127.0.0.1:8765/dashboard/validate/) directly. This lets a reviewer choose by date and run ID without displaying detection maps or predicted totals. Keep the local server running. There is no separate server or API key.

If the review page reports that the service is unavailable, check that `backend\reference_validation.py` is beside `main.py`. Restart the server and use the new browser URL. A 404 usually means the ZIP was extracted into an extra folder.

## Create a reference sample

- Choose a saved run. Check both acquisition dates and the coordinates. Review only observations for which the two images are comparable. Clouds, seasonal differences, haze, shadows and misalignment can mislead both the algorithm and a human observer.
- For a first review, keep **Binary** selected. Choose **Random pixel** to zoom to one usable cell. State what you can verify for the white target using **Stable** or **Changed** below the images. Choose **Skip** when uncertain. Press **Random pixel** again for another location. Shortcuts are N for another pixel, S for stable and C for changed.
- To label by hand, choose a tool on the right, then click either date. A mark always covers exactly one cell. The other date shows the same cell. Zoom with +, − or the wheel. Use **Pan** or Shift-drag to move both images together. **Erase**, **Undo**, **Redo** and the eye icon control your marks. Dark excluded cells cannot be labeled. Row and column start at zero.
- A random target is selected uniformly among usable, unlabeled pixels, regardless of predictions. Skips may reappear. Selective skipping, cherry-picking changes and spatially clustered samples can bias scores. Plan an independent sample appropriate to the study area. Include both classes where the evidence supports them and report missing classes honestly.
- Drafts are stored per run in this browser on this local origin. **Download draft PNG** backs up the labels. Saving a score clears the active draft and retains a separate submission. **View scores** provides prior submissions and downloads.
- Use independent reference observations where possible, such as dated high-resolution imagery or field records. Record the source and sampling method in the note. A person's interpretation of the same satellite images is a comparison with those judgments. It does not establish field accuracy. If you already saw a prediction layer or adjusted the thresholds to match these labels, use a fresh independent reviewer or independent reference data for evaluation. Never relabel a held-out sample to improve a score.
- Only confirm the independence statement if true. Press **Calculate scores**. The app cannot verify independence or representativeness. A tiny or single-class sample can be useful for testing the workflow but cannot substantiate overall performance.

## Import your own mask

Choose **Binary** or **By category** before marking any pixels. Back up then clear a draft to switch formats. **Upload mask** accepts a single, opaque, 8-bit grayscale PNG up to 2 MB on exactly the same grid. The import panel displays the required dimensions and exports the grid metadata. Set values numerically. In binary mode black (0) means stable, 1 means changed, 255 is ignored. The value 1 looks nearly black. Do not threshold an ordinary picture or use a predicted mask.

| Category mode code | Reference meaning |
|---|---|
| 0 | Stable |
| 1 | Water loss |
| 2 | Water gain |
| 3 | Vegetation loss |
| 4 | Vegetation gain |
| 5 | Possible built-up gain |
| 6 | Appearance only |
| 7 | Uncertain signal, counted as flagged |
| 255 | Unlabeled or excluded |

Use 255 whenever you cannot make the reference judgment. Code 7 represents a flagged class. Use it only with a labeling protocol that defines that class. PNG dimensions alone cannot prove geographic alignment. Verify scene IDs, dates, position and row order before import. GeoNex reference PNGs carry tags identifying the run and label format. The app rejects conflicting tags. A selected region uses the full original grid with pixels outside the region ignored. Never resize an image of the map to make a reference.

## Understand the scores

Only labeled pixels inside the shared usable area contribute. Coverage is the fraction of usable pixels with reference labels. In the confusion matrix, rows describe your reference and columns describe predictions. The positive class includes all flagged categories, including appearance-only and uncertain signals.

- **Accuracy** is the fraction of all evaluated pixels that agree.
- **Precision** is the fraction of predicted changes that your reference confirms.
- **Recall** is the fraction of reference changes the detector identified.
- **F1** balances precision and recall. **IoU** divides the overlap of changed pixels by the union of both change sets.
- **N/A** means the denominator is zero. Category mode also provides exact class agreement, an eight-class matrix and one-versus-rest scores for every category.

Each submission creates `data/results/<run>/references/<id>/reference.png` and `metrics.json`. The dashboard reads the latest `validation.json`. Export original-grid label coordinates as CSV, scores as JSON or the reference PNG from **View scores**. The original static change report remains as generated at analysis time. Reanalysis produces a separate run.

## Check the metric code

Run this optional offline check from the project folder.

```powershell
.\.venv\Scripts\python.exe checks\check_validation.py
```

The test uses small hand-counted arrays in memory. It verifies known scores, missing classes, ignored pixels, category metrics and PNG errors. It never writes scores to any analysis.
