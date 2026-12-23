"""GeoNex phase 2. Run from the project folder with python backend/download_pair.py."""

import json
import os
import re
import ssl
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

# Prefer the system CA bundle when available. Always verify HTTPS.
ca_file = ssl.get_default_verify_paths().cafile
if ca_file:
    os.environ.setdefault("GDAL_CURL_CA_BUNDLE", ca_file)

import numpy as np
import rasterio
from PIL import Image
from rasterio.transform import from_origin
from rasterio.warp import transform
from rasterio.windows import Window

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
SOURCE = "https://sentinel-cogs.s3.us-west-2.amazonaws.com/sentinel-s2-l2a-cogs/"
# Earth Search asset name -> Sentinel-2 band name, native metres per pixel
BANDS = {
    "blue": ("B02", 10),
    "green": ("B03", 10),
    "red": ("B04", 10),
    "nir": ("B08", 10),
    "swir16": ("B11", 20),
    "scl": ("SCL", 20),
}
NAMES = ("before", "after")
SIDE = 5000


def require(condition, message):
    if not condition:
        raise ValueError(message)


def inspect_pair(pair):
    """Check the saved records and compute one square in the tile's UTM grid."""
    lat, lon = (float(pair["center"][k]) for k in ("lat", "lon"))
    require(-85 <= lat <= 85 and -180 <= lon <= 180, "Invalid coordinates.")
    require(pair["side_km"] == 5, "This version accepts the Phase 1 5 km selection.")
    props = [pair[n]["properties"] for n in NAMES]
    dates = [
        datetime.fromisoformat(p["datetime"].replace("Z", "+00:00")) for p in props
    ]
    require(dates[0].date() < dates[1].date(), "Choose two different dates in order.")
    require(props[0]["grid:code"] == props[1]["grid:code"], "Choose a shared tile.")
    crs = int(props[0]["proj:epsg"])
    require(crs // 100 in (326, 327) and 1 <= crs % 100 <= 60, "Expected a UTM tile.")
    for name, p, date in zip(NAMES, props, dates):
        scene = pair[name]
        require(scene["collection"] == "sentinel-2-l2a", "Expected Sentinel-2 L2A.")
        require(p["proj:epsg"] == crs, "Different projections. Pick a shared tile.")
        require(
            re.fullmatch(r"S2[A-Z]_[0-9]{2}[A-Z]{3}_[0-9]{8}_[0-9]+_L2A", scene["id"]),
            "Unsupported Earth Search item ID.",
        )
        require(scene["id"].split("_")[2] == date.strftime("%Y%m%d"), "Date mismatch.")
        for key, (band, _) in BANDS.items():
            asset = scene["assets"][key]
            href = asset["href"]
            require(
                href.startswith(SOURCE)
                and href.endswith(f"/{scene['id']}/{band}.tif")
                and re.fullmatch(r"[A-Za-z0-9_/]+\.tif", href[len(SOURCE) :]),
                f"Unexpected URL for {band}. Save a fresh pair from the Phase 1 map.",
            )
            if key != "scl":
                require(
                    asset["eo:bands"][0]["common_name"] == key, f"Band mismatch: {band}"
                )

    xs, ys = transform("EPSG:4326", crs, [lon], [lat])
    # Snap the center by at most 10 m on each axis so no raw pixels are interpolated.
    x, y = round(xs[0] / 20) * 20, round(ys[0] / 20) * 20
    return crs, x - SIDE // 2, y + SIDE // 2


def fetch_band(folder, scene, key, crs, west, north):
    """Read a window of the remote Cloud Optimized GeoTIFF at native resolution."""
    band, step = BANDS[key]
    size = SIDE // step
    asset = scene["assets"][key]
    grid = from_origin(west, north, step, step)
    options = dict(
        GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
        GDAL_HTTP_MAX_RETRY="2",
        GDAL_HTTP_RETRY_DELAY="2",
        GDAL_HTTP_CONNECTTIMEOUT="15",
        GDAL_HTTP_TIMEOUT="60",
    )
    with rasterio.Env(**options), rasterio.open(asset["href"], driver="GTiff") as src:
        require(
            src.crs and src.crs.to_epsg() == crs and src.count == 1,
            f"Wrong grid for {band}.",
        )
        require(src.res == (step, step), f"Unexpected pixel size for {band}.")
        col, row = (~src.transform) * (west, north)
        col, row = round(col), round(row)
        require(
            0 <= col <= src.width - size and 0 <= row <= src.height - size,
            "The square crosses a tile edge. Pick a different shared tile or move the center.",
        )
        window = Window(col, row, size, size)
        require(
            src.window_transform(window).almost_equals(grid),
            f"Misaligned grid for {band}.",
        )
        pixels = src.read(1, window=window)
        nodata = (
            src.nodata if src.nodata is not None else asset["raster:bands"][0]["nodata"]
        )
        require(nodata == 0, f"Unsupported nodata for {band}.")
    path = folder / (band + ".tif")
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        width=size,
        height=size,
        count=1,
        crs=crs,
        transform=grid,
        dtype=pixels.dtype,
        nodata=nodata,
        compress="deflate",
    ) as out:
        out.write(pixels, 1)
        out.set_band_description(1, band + " " + key)
        out.update_tags(
            scene=scene["id"],
            acquired=scene["properties"]["datetime"],
            source=asset["href"],
            data_kind="class" if key == "scl" else "raw_DN",
        )
    print(f"  {folder.name}/{band}.tif   {size} x {size}   {step} m", flush=True)
    return key, pixels


def check_scene(folder, scene, grid):
    folder.mkdir()
    print(scene["id"], flush=True)
    with ThreadPoolExecutor(max_workers=3) as pool:
        arrays = dict(pool.map(lambda k: fetch_band(folder, scene, k, *grid), BANDS))

    # This is only a coverage check. The saved TIFFs remain unchanged.
    covered = np.ones((250, 250), dtype=bool)
    for array in arrays.values():
        ok = array != 0
        if ok.shape == (500, 500):
            ok = ok.reshape(250, 2, 250, 2).all(axis=(1, 3))
        covered &= ok
    require(
        covered.any(), "No usable footprint in this crop. Select a different scene."
    )
    screened = covered & np.isin(arrays["scl"], [2, 4, 5, 6, 7])
    rgb = np.stack([arrays[k] for k in ("red", "green", "blue")], axis=-1)
    props = scene["properties"]
    info = dict(
        id=scene["id"],
        acquired_utc=props["datetime"],
        full_scene_cloud_pct=props["eo:cloud_cover"],
        crop_covered_pct=round(100 * float(covered.mean()), 3),
        crop_screened_pct=round(100 * float(screened.mean()), 3),
        boa_offset_applied=props.get("earthsearch:boa_offset_applied"),
        processing_baseline=props.get("s2:processing_baseline"),
    )
    return info, covered, screened, rgb


def download_pair(source):
    if not source.is_file():
        raise ValueError(
            f"Missing {source}. Save pair.json from the map and move it there."
        )
    require(source.stat().st_size <= 5_000_000, "Unexpectedly large pair file.")
    original = source.read_bytes()
    pair = json.loads(original)
    grid = inspect_pair(pair)
    crs, west, north = grid
    RAW.mkdir(parents=True, exist_ok=True)
    target = RAW / ("pair_" + uuid4().hex[:12])
    audit = dict(
        center=pair["center"],
        crs=f"EPSG:{crs}",
        side_m=SIDE,
        west_south_east_north=[west, north - SIDE, west + SIDE, north],
        bands=BANDS,
        nodata=0,
        values="Original DN and SCL. No offsets applied by GeoNex.",
        screen="All bands nonzero in the 20 m cell, SCL in 2,4,5,6,7.",
    )
    print(f"Reading a 5 km square in EPSG:{crs} ...", flush=True)
    # Publish a result only after both sets of six files have finished.
    with TemporaryDirectory(dir=RAW) as tmp:
        folder = Path(tmp) / "result"
        folder.mkdir()
        both = np.ones((250, 250), dtype=bool)
        screened = both.copy()
        images = {}
        for name in NAMES:
            info, valid, clear, rgb = check_scene(folder / name, pair[name], grid)
            audit[name] = info
            both &= valid
            screened &= clear
            images[name] = rgb
        require(both.any(), "No common data. Choose another pair.")
        audit["both_covered_pct"] = round(100 * float(both.mean()), 3)
        audit["both_screened_pct"] = round(100 * float(screened.mean()), 3)
        # Display stretch only. Never use PNGs for spectral analysis.
        values = np.concatenate([x[x > 0] for x in images.values()])
        low, high = np.percentile(values, [1, 99.5])
        for name, rgb in images.items():
            preview = (
                np.clip((rgb.astype("float32") - low) / max(1, high - low), 0, 1)
                ** 0.75
            )
            preview[(rgb == 0).any(axis=2)] = 0
            Image.fromarray((255 * preview).astype("uint8")).save(
                folder / (name + ".png")
            )
        (folder / "pair.json").write_bytes(original)
        (folder / "audit.json").write_text(
            json.dumps(audit, indent=2), encoding="utf-8"
        )
        folder.rename(target)
    print(f"Saved 12 GeoTIFFs and two PNG previews in {target}")
    print(
        f"Common coverage: {both.mean():.2%} | After SCL screening: {screened.mean():.2%}"
    )
    if not screened.any():
        print(
            "No common pixels pass screening. Choose a different pair before analysis."
        )
    elif not both.all():
        print("Partial coverage. Exclude missing pixels during preprocessing.")
    if audit["before"]["boa_offset_applied"] != audit["after"]["boa_offset_applied"]:
        print("Reflectance offset flags differ. Check calibration in Phase 3.")
    return target


if __name__ == "__main__":
    try:
        source = Path(sys.argv[1]) if len(sys.argv) > 1 else RAW / "pair.json"
        download_pair(source)
    except KeyError as exc:
        sys.exit(f"Missing field {exc}. Export pair.json again from the Phase 1 map.")
    except (
        ValueError,
        TypeError,
        IndexError,
        OSError,
        rasterio.errors.RasterioError,
    ) as exc:
        sys.exit(f"Download stopped: {exc}")
