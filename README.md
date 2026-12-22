# GeoNex Pro
Local FastAPI + custom responsive HTML/CSS/JS dashboard. Python 3.11 recommended.

## Windows PowerShell
Extract ZIP, open GeoNex_Pro in VS Code, then run:
```
py -3.11 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe test_api.py
.venv\Scripts\python.exe -m uvicorn server:app --host 127.0.0.1 --port 8000
```
Open http://127.0.0.1:8000. Leaflet and basemap require internet; core processing does not.

## Data
Use two verified dates of the same region. RGB PNG/JPEG: band order 1,2,3 and divisor 255. Confirm region manually; ORB registration can reject low-texture pairs. For stacked Sentinel-2 TIFFs specify actual band positions in R,G,B,NIR,SWIR1,SWIR2 order (B04,B03,B02,B08,B11,B12), and actual reflectance divisor (often 10000, but offsets may need correction before upload). Separate JP2 bands must first be stacked and resampled in QGIS or another GIS. Crop to <=12 million pixels, preferably much smaller. Mask clouds/shadows externally. Verify acquisition dates and geographic overlap. CRS reprojection is not proof of precise registration. RGB only produces unclassified changes, not semantic land cover. No physical area without CRS or verified pixel size.

## ML and evidence
MiniBatchKMeans fits shared RGB + green-minus-red features on sampled pixels from both dates; reports cluster transitions, not semantic classes or accuracy. Spectral thresholds separately produce candidate change categories. Score = min(100, 3*vegetation-loss% + 2*built-up-gain% + 4*water-loss% + .5*unclassified-change%). This is a custom heuristic. Validation requires aligned integer reference mask (codes in UI); no accuracy without reference. Synthetic test is not real-world validation.

## Architecture
Browser -> FastAPI -> rasterio/OpenCV engine -> shared clustering -> statistics, hotspots, exports. Results kept in memory (last three analyses). No authentication; local single-user prototype. Map uses approximate bounds overlay, not a fully warped web map. Exports: PNG, CSV, PDF summary, TIFF mask, GeoJSON changed polygons when georeferenced. No trained semantic model, cloud detection, agricultural classification, protection zones, forecasting, recurring alerts, manual annotation or external LLM. UI not browser-tested. Real dataset not supplied. Test API with synthetic imagery passed.
