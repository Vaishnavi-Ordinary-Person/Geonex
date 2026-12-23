"""GeoNex Phase 9. Run with the project Python using python backend/main.py."""

import calendar
import io
import json
import logging
import math
import os
import re
import sys
import threading
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode, urlparse
from urllib.request import Request as URLRequest, urlopen
from uuid import uuid4

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
WEB = ROOT / "web" / "phase5"
sys.path.insert(0, str(HERE))
try:
    import download_pair as ingest
    import preprocess as prep
    import detect
    import impact_engine
    import reference_validation
    import environment_report
    import numpy as np
    import rasterio as rio
    from rasterio.warp import (
        calculate_default_transform,
        reproject,
        Resampling,
        transform_bounds,
        transform,
    )
    from PIL import Image
    from fastapi import FastAPI, HTTPException, Request, Body
    from fastapi.responses import FileResponse, Response, JSONResponse
    from fastapi.staticfiles import StaticFiles
    from pydantic import BaseModel, ConfigDict, Field, model_validator
    from starlette.middleware.trustedhost import TrustedHostMiddleware
    import uvicorn
except ModuleNotFoundError as exc:
    sys.exit(
        f"Missing {exc.name}. Check the backend scripts and run Start-GeoNex.cmd from your project folder."
    )
for module, names in [
    (ingest, ["inspect_pair", "download_pair"]),
    (prep, ["align", "save"]),
    (detect, ["run", "read_pair"]),
]:
    if not all(callable(getattr(module, n, None)) for n in names):
        sys.exit(
            f"Incomplete file: {module.__file__}. Restore the complete script from its phase ZIP."
        )
if not (WEB / "index.html").exists():
    sys.exit(
        f"Missing {WEB / 'index.html'}. Extract the Phase 5 ZIP in the project root."
    )

app = FastAPI(
    title="GeoNex",
    version="9.0",
    description="Local Sentinel-2 change detection. One worker per project.",
)
ALLOWED_HOSTS = [
    host.strip()
    for host in os.environ.get(
        "GEONEX_ALLOWED_HOSTS", "localhost,127.0.0.1,testserver"
    ).split(",")
    if host.strip()
]
app.add_middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS)
LOG = logging.getLogger("uvicorn.error")
BASE = "https://earth-search.aws.element84.com/v1"
PROCESSED = ROOT / "data" / "processed"
RESULTS = ROOT / "data" / "results"
JOBS = ROOT / "data" / "jobs"
JOBS.mkdir(parents=True, exist_ok=True)
POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="geonex")
LOCK = threading.RLock()
ACTIVE = set()
SEARCHES = OrderedDict()
PAIR_RE = r"pair_[0-9a-f]{12}_[0-9a-f]{8}"
RUN_RE = r"run_[0-9a-f]{12}"
FILES = {
    "csv": "areas.csv",
    "json": "stats.json",
    "html": "report.html",
    "tif": "change_mask.tif",
    "png": "change_map.png",
    "evidence": "evidence.tif",
    "labels": "labels.png",
    "before": "before.png",
    "after": "after.png",
    "overlay": "overlay.png",
}
FILES.update({key.lower(): key + ".tif" for key in ("NDVI", "NDWI", "MNDWI", "NDBI")})


@app.middleware("http")
async def local_only(request: Request, call_next):
    if request.method == "POST":
        origin = request.headers.get("origin")
        if origin and urlparse(origin).hostname != request.url.hostname:
            return JSONResponse({"detail": "Please use the GeoNex server tab."}, 403)
        if int(request.headers.get("content-length", "0")) > 2_000_000:
            return JSONResponse(
                {
                    "detail": "Please upload only the small pair.json file or reference mask."
                },
                413,
            )
    return await call_next(request)


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Search(Model):
    lat: float = Field(ge=-85, le=85)
    lon: float = Field(ge=-180, le=180)
    before: str = Field(pattern=r"^20[0-9]{2}-(0[1-9]|1[0-2])$")
    after: str = Field(pattern=r"^20[0-9]{2}-(0[1-9]|1[0-2])$")

    @model_validator(mode="after")
    def check_dates(self):
        if self.before >= self.after:
            raise ValueError("After must be a later month than Before.")
        return self


class Thresholds(Model):
    ndvi: float = Field(default=0.20, gt=0, le=2)
    mndwi: float = Field(default=0.15, gt=0, le=2)
    ndbi: float = Field(default=0.20, gt=0, le=2)
    rgb: float = Field(default=0.15, ge=0, le=1)
    ssim: float = Field(default=0.80, ge=-1, le=1)
    min_pixels: int = Field(default=4, ge=1, le=62500)


class Analysis(Model):
    search_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    choice: int = Field(default=0, ge=0)
    processed: str | None = Field(default=None, pattern="^" + PAIR_RE + "$")
    thresholds: Thresholds = Field(default_factory=Thresholds)
    roi: tuple[float, float, float, float] | None = Field(
        default=None,
        description="Optional WGS84 west,south,east,north box intersected with the selected crop.",
    )

    @model_validator(mode="after")
    def check_request(self):
        if bool(self.processed) == bool(self.search_id):
            raise ValueError("Choose either a search result or a saved Phase 3 pair.")
        if self.roi:
            w, s, e, n = self.roi
            if not (-180 <= w < e <= 180 and -85 <= s < n <= 85):
                raise ValueError("Invalid ROI.")
        return self


def read(path):
    return json.loads(path.read_bytes())


def write(path, data):
    tmp = path.with_suffix("." + uuid4().hex + ".tmp")
    tmp.write_text(json.dumps(data, allow_nan=False), encoding="utf-8")
    os.replace(tmp, path)


def get_month(q, month):
    year, num = map(int, month.split("-"))
    end = calendar.monthrange(year, num)[1]
    params = dict(
        collections="sentinel-2-l2a",
        intersects=json.dumps(
            dict(type="Point", coordinates=[q.lon, q.lat]), separators=(",", ":")
        ),
        datetime=f"{month}-01T00:00:00Z/{month}-{end}T23:59:59Z",
        limit=50,
    )
    url = BASE + "/search?" + urlencode(params)
    with urlopen(
        URLRequest(url, headers={"User-Agent": "GeoNex-Local/5.0"}), timeout=35
    ) as response:
        return json.load(response)["features"]


def crop_record(q, x, y):
    return dict(
        center=dict(lat=q.lat, lon=q.lon),
        side_km=5,
        bands=list(ingest.BANDS),
        before=x,
        after=y,
    )


def fits(q, item):
    try:
        p = item["properties"]
        if not math.isfinite(p["eo:cloud_cover"]) or not p["grid:code"]:
            return False
        if any(
            not item["assets"][key]["href"].startswith(ingest.SOURCE)
            for key in ingest.BANDS
        ):
            return False
        info = item["assets"]["swir16"]
        # Reject tile-edge crops before the user runs a download, when metadata permits.
        if "proj:transform" in info and "proj:shape" in info:
            tr = rio.Affine(*info["proj:transform"][:6])
            xs, ys = transform(4326, p["proj:epsg"], [q.lon], [q.lat])
            px, py = (~tr) * (round(xs[0] / 20) * 20, round(ys[0] / 20) * 20)
            h, w = info["proj:shape"]
            if not (125 <= px <= w - 125 and 125 <= py <= h - 125):
                return False
        return True
    except (KeyError, TypeError, ValueError, AttributeError, IndexError):
        return False


def scene_info(f):
    p = f["properties"]
    return dict(
        id=f["id"],
        date=p["datetime"][:10],
        cloud=p["eo:cloud_cover"],
        tile=p["grid:code"],
    )


def catalog(q, ids=None):
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            a, b = pool.map(lambda month: get_month(q, month), [q.before, q.after])
    except (OSError, ValueError, KeyError) as exc:
        LOG.warning("Earth Search failed: %s", exc)
        raise HTTPException(
            502,
            "Earth Search could not be reached. Check the internet connection or use a saved pair.",
        ) from exc
    candidates = []
    for group in (a, b):
        candidates.append([f for f in group if fits(q, f)])
    pairs = [
        (x, y)
        for x in candidates[0]
        for y in candidates[1]
        if x["properties"]["grid:code"] == y["properties"]["grid:code"]
        and (not ids or (x["id"], y["id"]) == ids)
    ]
    pairs.sort(key=lambda cells: sum(c["properties"]["eo:cloud_cover"] for c in cells))
    if ids and not pairs:
        raise HTTPException(
            422,
            "The selected records could not be verified for this crop. Search the map again.",
        )
    token = uuid4().hex
    if pairs:
        with LOCK:
            SEARCHES[token] = (q, pairs)
            while len(SEARCHES) > 10:
                SEARCHES.popitem(last=False)
    return dict(
        search_id=token if pairs else None,
        query=q.model_dump(),
        counts=[len(a), len(b)],
        side_km=5,
        pairs=[dict(before=scene_info(x), after=scene_info(y)) for x, y in pairs],
    )


@app.post("/api/search")
def search(q: Search):
    """Find real observations with the same tile. Up to 50 records per month."""
    return catalog(q)


@app.post("/api/inspect")
def inspect(payload: dict = Body(...)):
    """Import Phase 1 pair.json. Only coordinates, dates and IDs are used to recheck the catalog."""
    try:
        q = Search(
            lat=payload["center"]["lat"],
            lon=payload["center"]["lon"],
            before=payload["before"]["properties"]["datetime"][:7],
            after=payload["after"]["properties"]["datetime"][:7],
        )
        ids = (payload["before"]["id"], payload["after"]["id"])
    except (ValueError, KeyError, TypeError, IndexError) as exc:
        raise HTTPException(
            422, "Use a Phase 1 pair.json file with two distinct months."
        ) from exc
    data = catalog(q, ids)
    data["capabilities"] = {
        "bands": list(ingest.BANDS),
        "indices": ["NDVI", "NDWI", "MNDWI", "NDBI"],
        "analysis_grid_m": 20,
    }
    return data


def check_path(parent, key, pattern, marker):
    if not re.fullmatch(pattern, key):
        raise HTTPException(404, "Unknown selection.")
    folder = parent / key
    if folder.is_symlink() or not (folder / marker).is_file():
        raise HTTPException(404, "This result is no longer available on disk.")
    return folder


def prepared(key):
    return check_path(PROCESSED, key, PAIR_RE, "report.json")


def summarise(r):
    return dict(
        center=r["center"],
        before=r["before"]["datetime"][:10],
        after=r["after"]["datetime"][:10],
        roi=r.get("roi"),
        valid_pct=100 * r["valid_fraction"],
        scenes=[r["before"]["id"], r["after"]["id"]],
    )


def folders(parent, pattern, file):
    paths = [
        f
        for f in parent.glob("*/" + file)
        if re.fullmatch(pattern, f.parent.name) and not f.parent.is_symlink()
    ]
    for path in sorted(paths, key=lambda a: a.stat().st_mtime, reverse=True):
        try:
            info = read(path)
            record = summarise(info.get("phase3", info))
            if "changed" in info:
                record.update(ha=info["changed"]["hectares"])
            yield dict(id=path.parent.name, **record)
        except (KeyError, ValueError, TypeError, OSError):
            continue


@app.get("/api/history")
def history():
    return dict(
        processed=list(folders(PROCESSED, PAIR_RE, "report.json")),
        results=list(folders(RESULTS, RUN_RE, "stats.json")),
    )


def update(jid, status, progress, stage, **values):
    with LOCK:
        data = dict(id=jid, status=status, progress=progress, stage=stage, **values)
        write(JOBS / (jid + ".json"), data)


def job_state(jid):
    if not re.fullmatch(r"[0-9a-f]{32}", jid):
        raise HTTPException(404, "Unknown job.")
    with LOCK:
        path = JOBS / (jid + ".json")
        if not path.is_file():
            raise HTTPException(404, "Unknown job.")
        data = read(path)
        if data["status"] in ("queued", "running") and jid not in ACTIVE:
            data.update(
                status="failed",
                error="The server was restarted. Run the analysis again.",
            )
        return data


@app.get("/api/jobs/{jid}")
def job(jid: str):
    return job_state(jid)


def persist_processed(raw_name, values):
    PROCESSED.mkdir(exist_ok=True, parents=True)
    dest = PROCESSED / (raw_name + "_" + uuid4().hex[:8])
    with TemporaryDirectory(dir=PROCESSED) as tmp:
        folder = Path(tmp) / "aligned"
        folder.mkdir()
        prep.save(folder, *values)
        folder.rename(dest)
    return dest


def crop_roi(folder, box):
    # Select cell centers on the Phase 3 grid. Do not warp category labels or invent new observations.
    report, arrays, valid, crs, tr, area = detect.read_pair(folder)
    rows, cols = np.indices(valid.shape)
    x, y = tr * (cols.ravel() + 0.5, rows.ravel() + 0.5)
    lon, lat = transform(crs, 4326, x, y)
    w, s, e, n = box
    chosen = (
        (np.array(lon) >= w)
        & (np.array(lon) <= e)
        & (np.array(lat) >= s)
        & (np.array(lat) <= n)
    ).reshape(valid.shape)
    source = ingest.RAW / report["raw_pair"]
    if (
        not re.fullmatch(r"pair_[0-9a-f]{12}", report["raw_pair"])
        or not (source / "audit.json").is_file()
    ):
        raise ValueError("An ROI requires the original Phase 2 audit file.")
    audit = read(source / "audit.json")
    rx, ry = transform(crs, audit["crs"], x, y)
    left, bottom, right, top = audit["west_south_east_north"]
    chosen &= (
        (np.array(rx) >= left)
        & (np.array(rx) < right)
        & (np.array(ry) > bottom)
        & (np.array(ry) <= top)
    ).reshape(valid.shape)
    valid &= chosen
    if not valid.any():
        raise ValueError(
            "No valid pixels intersect this ROI. Select a rectangle inside the crop."
        )
    stacks = dict(zip(ingest.NAMES, arrays))
    for name, arr in stacks.items():
        arr[:, ~valid] = prep.FILL
        report[name].pop("usable_pixels", None)
    report.pop("covered_pixels", None)
    report.update(
        roi=list(box),
        parent=folder.name,
        valid_fraction=float(valid.sum() / chosen.sum()),
        footprint_pixels=int(chosen.sum()),
        valid_pixels=int(valid.sum()),
        valid_hectares=float(valid.sum() * area / 10000),
    )
    return persist_processed(report["raw_pair"], (stacks, valid, report, crs, tr))


def process(jid, req, pair):
    stage = "Preparing analysis"

    def progress(n, message):
        nonlocal stage
        stage = message
        update(jid, "running", n, stage)

    try:
        if pair:
            progress(10, "Downloading 12 Sentinel-2 band crops")
            with TemporaryDirectory(dir=JOBS) as temp:
                source = Path(temp) / "pair.json"
                write(source, pair)
                raw = ingest.download_pair(source)
            progress(55, "Calibrating and aligning both dates")
            data = prep.align(pair, raw)
            progress(76, "Saving the shared valid mask")
            folder = persist_processed(raw.name, data)
        else:
            progress(67, "Reading the saved Phase 3 pair")
            folder = prepared(req.processed)
        if req.roi:
            progress(78, "Clipping the region of interest")
            folder = crop_roi(folder, req.roi)
        progress(82, "Detecting change and checking the area totals")
        result, stats = detect.run(folder, req.thresholds.model_dump())
        update(
            jid,
            "complete",
            100,
            "Analysis complete",
            run_id=result.name,
            processed=folder.name,
        )
    except Exception as exc:
        LOG.exception("Analysis %s failed during %s", jid, stage)
        if isinstance(exc, HTTPException):
            detail = exc.detail
        elif isinstance(exc, (ValueError, KeyError)):
            detail = str(exc)
        elif isinstance(exc, OSError):
            detail = "Could not read or save the imagery. Check your internet connection, disk space and terminal log."
        else:
            detail = "See the GeoNex terminal for details. Try a different pair."
        update(jid, "failed", 0, stage, error=detail[:600])
    finally:
        with LOCK:
            ACTIVE.discard(jid)


@app.post("/api/analyze", status_code=202)
def analyze(req: Analysis):
    """Submit a catalog choice or saved pair. No custom remote URLs are accepted."""
    pair = None
    if req.processed:
        prepared(req.processed)
    else:
        with LOCK:
            item = SEARCHES.get(req.search_id)
        if not item:
            raise HTTPException(409, "Search expired. Find scenes again.")
        q, pairs = item
        if req.choice >= len(pairs):
            raise HTTPException(422, "Select one of the available pairs.")
        pair = crop_record(q, *pairs[req.choice])
        try:
            ingest.inspect_pair(pair)
        except (KeyError, TypeError, ValueError) as exc:
            raise HTTPException(
                422, "This pair is missing compatible band metadata. Try another pair."
            ) from exc
    jid = uuid4().hex
    with LOCK:
        if len(ACTIVE) >= 3:
            raise HTTPException(
                429, "The local analysis queue is full. Wait for a run to finish."
            )
        ACTIVE.add(jid)
        update(jid, "queued", 0, "Queued")
        POOL.submit(process, jid, req, pair)
    return dict(id=jid, job_id=jid)


def result_folder(key):
    if re.fullmatch(r"[0-9a-f]{32}", key):
        job = job_state(key)
        if job["status"] != "complete":
            raise HTTPException(409, "Result is not ready.")
        key = job["run_id"]
    return check_path(RESULTS, key, RUN_RE, "stats.json")


@app.get("/api/results/{key}")
def result(key: str):
    folder = result_folder(key)
    stats = read(folder / "stats.json")
    layer_names = ["changes", "before", "after"]
    warnings = list(stats["notes"])
    if stats["phase3"]["valid_fraction"] < 0.5:
        warnings.append(
            "Under half the footprint passed screening. Try a clearer pair."
        )
    validated = (folder / "validation.json").is_file()
    exports = list(FILES) + ["alignment"] + (["validation"] if validated else [])
    if validated:
        warnings[0] = (
            "Reference labels are available. Sample independence and representativeness are unverified."
        )
    pdf_issue = environment_report.pdf_issue(folder, stats)
    if not pdf_issue:
        exports.append("pdf")
    return dict(
        id=folder.name,
        pdf_issue=pdf_issue,
        stats=stats,
        warnings=warnings,
        layers=layer_names,
        hotspots=region_list(folder, stats),
        validation=read(folder / "validation.json") if validated else None,
        exports=exports,
        report=f"/api/results/{folder.name}/report",
    )


@app.get("/api/results/{key}/report")
def report(key: str):
    return FileResponse(result_folder(key) / "report.html", media_type="text/html")


environment_report.install(app, result_folder)


@app.get("/api/results/{key}/export/{fmt}")
def export(key: str, fmt: str):
    folder = result_folder(key)
    if fmt == "alignment":
        item = prepared(read(folder / "stats.json")["source"]) / "alignment.png"
    elif fmt == "validation":
        item = folder / "validation.json"
    elif fmt in FILES:
        item = folder / FILES[fmt]
    else:
        raise HTTPException(404, "Unknown format.")
    if not item.is_file():
        raise HTTPException(404, "File no longer available.")
    return FileResponse(item, filename=item.name)


def display_grid(folder):
    with rio.open(folder / "change_mask.tif") as src:
        dst = rio.CRS.from_epsg(3857)
        tr, w, h = calculate_default_transform(
            src.crs, dst, src.width, src.height, *src.bounds
        )
        bounds = transform_bounds(dst, 4326, *rio.transform.array_bounds(h, w, tr))
        return src.crs, src.transform, dst, tr, w, h, bounds


@app.get("/api/results/{key}/bounds")
def map_bounds(key: str):
    west, south, east, north = display_grid(result_folder(key))[-1]
    return [[south, west], [north, east]]


@app.get("/api/results/{key}/layer/{layer}")
def map_layer(key: str, layer: str, category: int = 0):
    if layer not in ("changes", "before", "after") or not 0 <= category < len(
        detect.NAMES
    ):
        raise HTTPException(404, "Unknown overlay.")
    folder = result_folder(key)
    crs, tr, dst, out, w, h, _ = display_grid(folder)
    labels = np.asarray(Image.open(folder / "labels.png"))
    if layer == "changes":
        pixels = np.array(Image.open(folder / "overlay.png").convert("RGBA"))
        if category:
            pixels[labels != category, 3] = 0
    else:
        pixels = np.array(Image.open(folder / (layer + ".png")).convert("RGBA"))
        pixels[labels == 255, 3] = 0
    data = np.zeros((4, h, w), dtype="uint8")
    reproject(
        np.moveaxis(pixels, 2, 0).copy(),
        data,
        src_crs=crs,
        src_transform=tr,
        dst_crs=dst,
        dst_transform=out,
        resampling=Resampling.nearest,
        tolerance=0.0,
    )
    buf = io.BytesIO()
    Image.fromarray(np.moveaxis(data, 0, 2)).save(buf, format="PNG")
    return Response(
        buf.getvalue(),
        media_type="image/png",
        headers={"Cache-Control": "private, max-age=3600"},
    )


def region_list(folder, stats, limit=10):
    """Top contiguous detections for the API. Eight-neighbour, same-category pixels."""
    with rio.open(folder / "change_mask.tif") as src:
        mask = src.read(1)
        crs, tr = src.crs, src.transform
    h, w = mask.shape
    seen = np.zeros_like(mask, dtype=bool)
    regions = []
    for row, col in zip(*np.where((mask > 0) & (mask < 255))):
        if seen[row, col]:
            continue
        c = int(mask[row, col])
        pts = [(int(row), int(col))]
        seen[row, col] = True
        for y, x in pts:
            for v in range(max(0, y - 1), min(h, y + 2)):
                for u in range(max(0, x - 1), min(w, x + 2)):
                    if not seen[v, u] and int(mask[v, u]) == c:
                        seen[v, u] = True
                        pts.append((v, u))
        if len(pts) >= 16:
            regions.append((len(pts), c, pts))
    answer = []
    for count, c, pts in sorted(regions, key=lambda v: -v[0])[:limit]:
        yy, xx = np.array(pts).T
        x, y = tr * (float(xx.mean()) + 0.5, float(yy.mean()) + 0.5)
        lon, lat = transform(crs, 4326, [x], [y])
        answer.append(
            dict(
                code=c,
                patch=int(pts[0][0] * w + pts[0][1]) + 1,
                category=detect.NAMES[c],
                pixels=count,
                hectares=count * stats["pixel_m2"] / 10000,
                center=dict(lat=lat[0], lon=lon[0]),
                bbox=[
                    int(xx.min()),
                    int(yy.min()),
                    int(xx.max()) + 1,
                    int(yy.max()) + 1,
                ],
            )
        )
    return answer


impact_engine.install(app, result_folder)

reference_validation.install(
    app,
    result_folder,
    read,
    write,
    LOCK,
    lambda: folders(RESULTS, RUN_RE, "stats.json"),
)


app.mount("/", StaticFiles(directory=WEB, html=True), name="viewer")
if __name__ == "__main__":
    uvicorn.run(
        app,
        host=os.environ.get("GEONEX_HOST", "127.0.0.1"),
        port=int(os.environ.get("GEONEX_PORT") or os.environ.get("PORT") or "8765"),
    )
