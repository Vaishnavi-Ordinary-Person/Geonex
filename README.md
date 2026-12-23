# 🌍 GeoNex
### See the change. Understand the impact. Protect the future. 🛰️

**What happens to our land between two satellite images?**

GeoNex is a local-first environmental intelligence platform that compares Sentinel-2 satellite imagery from two different dates to identify potential land changes, discover hotspots and generate environmental reports.

---

## 🚀 What makes GeoNex special?

| Feature | What it does |
|---|---|
| 🛰️ Change Detection | Compares satellite images across two dates |
| 🔥 Hotspot Explorer | Identifies and ranks candidate change areas |
| 📊 Impact Scoring | Prioritizes areas for environmental review |
| 📑 Smart Reports | Generates downloadable environmental PDF reports |
| 🧪 Validation | Compares detected changes with human-reviewed labels |

## ⚙️ How does it work?

```text
📍 Choose Location & Dates
          ↓
🛰️ Fetch Sentinel-2 Images
          ↓
🧹 Preprocess & Align Images
          ↓
🔍 Detect Environmental Changes
          ↓
🔥 Identify & Rank Hotspots
          ↓
📊 Generate Insights & Reports
```

## 🛠️ Tech Stack

- **Backend:** Python, FastAPI
- **Satellite Data:** Sentinel-2 L2A, Earth Search
- **Geospatial:** Rasterio, Shapely
- **Analysis:** NumPy, SciPy, NDVI, NDWI, NDBI, SSIM
- **Frontend:** HTML, CSS, JavaScript, Leaflet
- **Reports:** ReportLab

## 🏃 Get Started

**Requirements:** Windows, Python 3.12 and internet access for initial setup and imagery downloads.

```powershell
git clone <YOUR_REPOSITORY_URL>
cd geocruxai
.\Start-GeoNex.cmd
```

Open GeoNex:

🌐 Dashboard: http://127.0.0.1:8765/dashboard/

📖 API Docs: http://127.0.0.1:8765/docs

## 🚢 Deployment

GeoNex is a standard Python 3.12 web app, so it runs anywhere Python runs — a git-connected
platform, a container, or another machine on your LAN. Three environment variables control how
it listens (all optional; local defaults are unchanged):

| Variable | Default | Purpose |
|---|---|---|
| `GEONEX_HOST` | `127.0.0.1` | Bind address. Set `0.0.0.0` to accept outside connections |
| `GEONEX_PORT` | `PORT`, else `8765` | Listen port (a platform `PORT` is picked up automatically) |
| `GEONEX_ALLOWED_HOSTS` | `localhost,127.0.0.1,testserver` | Comma-separated `Host` allowlist; use `*` for any |

**Git-connected host (Render, Railway, Fly, Koyeb).** The repo ships `requirements.txt`, a
`Procfile` and a `render.yaml` blueprint. On Render:

1. Push this repo to GitHub.
2. Choose **New → Blueprint**, pick the repo and apply. Render installs `requirements.txt` and
   starts `python backend/main.py` on the injected `$PORT`, bound to `0.0.0.0` with
   `GEONEX_ALLOWED_HOSTS=*` (preset in `render.yaml`).
3. Open the generated `https://<name>.onrender.com` URL; `/dashboard/` is the entry point.

**Docker (self-hosting).** A `Dockerfile` and `docker-compose.yml` are included:

```powershell
docker compose up --build
```

The container serves http://localhost:8765/ and mounts `./data` so saved runs persist.

**Hosted-run notes.** Free tiers reset the filesystem on each deploy, so searches and runs in
`data/` need a persistent disk to survive; outbound internet is required for Earth Search (AWS)
imagery and OpenStreetMap tiles; and there is no authentication, so put a reverse-proxy login in
front before sharing a public URL widely.

## 🔐 Why GeoNex?

- 🏠 Runs locally on your machine.
- 🔑 No API keys or cloud account required.
- 🔒 No telemetry; analysis data stays local.
- 📂 Saved analyses and reports remain accessible offline.

## ⚠️ A Quick Reality Check

GeoNex identifies **potential environmental changes**, not confirmed environmental damage. Cloud cover, seasonal variation and image alignment can affect results. Human review is essential.

---

## 🌱 Our Vision

We believe satellite data should be more than pixels on a screen.

**GeoNex turns satellite observations into insights that help people investigate our changing planet.**

<p align="center">
  🛰️ <b>Observe.</b> 🔍 <b>Analyze.</b> 🌍 <b>Understand.</b>
  <br/><br/>
  Made with 💚 for a better planet.
</p>
