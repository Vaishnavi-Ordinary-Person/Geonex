"""Phase 3 for GeoNex. Place beside Phase 2's download_pair.py, then run it."""

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode
from urllib.request import urlopen
from uuid import uuid4

try:
    from download_pair import BANDS, NAMES, RAW, ROOT, SIDE, inspect_pair, require
except ModuleNotFoundError as exc:
    if exc.name == "download_pair":
        sys.exit("Place this script in backend next to download_pair.py from Phase 2.")
    raise

import numpy as np
import rasterio as rio
from PIL import Image
from rasterio.transform import from_origin
from rasterio.warp import Resampling, reproject, transform, transform_bounds
from rasterio.windows import Window

ORDER = ("red", "green", "blue", "nir", "swir16", "scl")
LABELS = tuple(BANDS[key][0] for key in ORDER)
STEP = 20
FILL = -9999.0
C1 = "sentinel-2-c1-l2a"
C1_BASE = (
    "https://e84-earth-search-sentinel-data.s3.us-west-2.amazonaws.com/" + C1 + "/"
)


def read_json(path):
    return json.loads(path.read_bytes())


def select_folder():
    if len(sys.argv) == 2:
        folder = Path(sys.argv[1])
        return folder if folder.is_dir() else RAW / folder.name
    options = sorted(f.parent for f in RAW.glob("pair_*/audit.json"))
    require(
        options, "No downloaded pair found. Run python backend/download_pair.py first."
    )
    if len(options) == 1:
        return options[0]
    for i, path in enumerate(options, 1):
        a = read_json(path / "audit.json")
        print(i, path.name, a["center"], *(a[s]["acquired_utc"][:10] for s in NAMES))
    n = int(input("Choose the number of the pair to process: "))
    require(1 <= n <= len(options), "Choose a number in the list.")
    return options[n - 1]


def load_raw(folder, scene, crs, west, north):
    arrays = {}
    for key, (band, step) in BANDS.items():
        with rio.open(folder / (band + ".tif"), driver="GTiff") as src:
            size = SIDE // step
            tags = src.tags()
            require(
                src.crs == crs
                and src.transform.almost_equals(from_origin(west, north, step, step))
                and src.shape == (size, size)
                and src.count == 1
                and src.nodata == 0,
                f"{folder.name}/{band}: grid or nodata mismatch. Download the pair again.",
            )
            require(
                tags.get("scene") == scene["id"]
                and tags.get("source") == scene["assets"][key]["href"]
                and tags.get("acquired") == scene["properties"]["datetime"]
                and src.descriptions[0] == band + " " + key,
                f"{folder.name}/{band}: scene, date or band mismatch.",
            )
            arrays[key] = src.read(1)
    require(arrays["scl"].max() <= 11, "Invalid Sentinel-2 classification codes.")
    return arrays


def matching_reference(scene, center):
    """Find the exact same ESA product, never a nearby date or a different processing run."""
    props = scene["properties"]
    day = props["datetime"][:10]
    product = props.get("s2:product_uri")
    require(product, "No product identifier for calibration verification.")
    query = urlencode(
        dict(
            collections=C1,
            intersects=json.dumps(
                dict(type="Point", coordinates=[center["lon"], center["lat"]]),
                separators=(",", ":"),
            ),
            datetime=f"{day}T00:00:00Z/{day}T23:59:59Z",
            limit=20,
        )
    )
    with urlopen(
        "https://earth-search.aws.element84.com/v1/search?" + query, timeout=35
    ) as response:
        candidates = json.load(response)["features"]
    for feature in candidates:
        p = feature["properties"]
        if (
            feature["collection"] == C1
            and p.get("s2:product_uri") == product
            and p.get("grid:code") == props["grid:code"]
        ):
            return feature
    raise ValueError(
        f"No matching Collection 1 product for {day}. Select a different observation in Phase 1."
    )


def verified_offset(ref, key, raw, crs, west, north, scale):
    """Compare original DNs with the independently encoded Collection 1 window."""
    band, step = BANDS[key]
    url = ref["assets"][key]["href"]
    require(
        url.startswith(C1_BASE) and url.endswith("/" + ref["id"] + "/" + band + ".tif"),
        "Unexpected reference asset URL.",
    )
    with rio.Env(
        GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
        GDAL_HTTP_MAX_RETRY="2",
        GDAL_HTTP_RETRY_DELAY="1",
        GDAL_HTTP_CONNECTTIMEOUT="15",
        GDAL_HTTP_TIMEOUT="50",
    ):
        with rio.open(url, driver="GTiff") as src:
            col, row = (~src.transform) * (west, north)
            window = Window(round(col), round(row), raw.shape[1], raw.shape[0])
            require(
                src.crs == crs
                and src.window_transform(window).almost_equals(
                    from_origin(west, north, step, step)
                ),
                f"{band}: reference grid mismatch.",
            )
            ref_scale, ref_offset = src.scales[0], src.offsets[0]
            require(
                np.isclose(ref_scale, scale)
                and np.isfinite(ref_offset)
                and src.nodata == 0,
                f"{band}: inconsistent reference metadata.",
            )
            data = src.read(1, window=window)
    require(data.shape == raw.shape, "Incomplete reference crop.")
    # Exclude zeros and clipped values at the low end of harmonized products.
    good = (raw > 1) & (data > 1)
    require(good.sum() >= 100, f"{band}: too few calibration samples.")
    diff = data[good].astype("int32") - raw[good].astype("int32")
    shift = int(np.median(diff))
    agreement = float((diff == shift).mean())
    require(
        agreement >= 0.999 and (shift == 0 or abs(shift * scale + ref_offset) < 1e-7),
        f"{band}: could not verify a consistent offset. Try another observation.",
    )
    return dict(
        scale=scale,
        offset=round(float(ref_offset + shift * scale), 10),
        method="matching Collection 1 DN comparison",
        reference=ref["id"],
        reference_uri=url,
        reference_offset=ref_offset,
        reference_minus_raw=shift,
        samples=int(diff.size),
        agreement=agreement,
    )


def calibration(scene, center, arrays, crs, west, north):
    props = scene["properties"]
    applied = props.get("earthsearch:boa_offset_applied")
    result, uncertain = {}, {}
    for key in ORDER[:-1]:
        meta = scene["assets"][key]["raster:bands"][0]
        scale = float(meta["scale"])
        offset = float(meta.get("offset", 0))
        require(0 < scale < 1 and np.isfinite(offset), "Invalid reflectance metadata.")
        if applied is True:
            result[key] = dict(
                scale=scale, offset=0.0, method="offset already applied by provider"
            )
        elif offset == 0 and (
            "offset" in meta or float(props["s2:processing_baseline"]) < 4
        ):
            result[key] = dict(scale=scale, offset=0.0, method="zero product offset")
        else:
            uncertain[key] = scale
    if uncertain:
        print(
            "Checking reflectance offsets against the matching Earth Search Collection 1 product...",
            flush=True,
        )
        try:
            ref = matching_reference(scene, center)

            def check_key(key):
                return key, verified_offset(
                    ref, key, arrays[key], crs, west, north, uncertain[key]
                )

            with ThreadPoolExecutor(max_workers=3) as pool:
                result.update(pool.map(check_key, uncertain))
        except (OSError, rio.errors.RasterioError) as exc:
            raise ValueError(
                f"Calibration needs internet access. Retry when connected. {exc}"
            ) from exc
    return result


def make_grid(crs, west, north):
    # Center a local equal-area projection on the snapped Phase 2 crop.
    lon, lat = transform(crs, 4326, [west + SIDE / 2], [north - SIDE / 2])
    dst = rio.CRS.from_string(
        f"+proj=laea +lat_0={lat[0]} +lon_0={lon[0]} +datum=WGS84 +units=m"
    )
    left, bottom, right, top = transform_bounds(
        crs, dst, west, north - SIDE, west + SIDE, north, densify_pts=41
    )
    width, height = int(np.ceil((right - left) / STEP)), int(
        np.ceil((top - bottom) / STEP)
    )
    affine = from_origin(
        (left + right - width * STEP) / 2,
        (top + bottom + height * STEP) / 2,
        STEP,
        STEP,
    )
    return dst, affine, (height, width)


def align(pair, raw_path):
    epsg, west, north = inspect_pair(pair)
    crs = rio.CRS.from_epsg(epsg)
    dst, tr, shape = make_grid(crs, west, north)

    def warp(a, step, categorical):
        fill = 0 if categorical else FILL
        out = np.full(shape, fill, dtype="uint8" if categorical else "float32")
        reproject(
            source=a,
            destination=out,
            src_crs=crs,
            src_transform=from_origin(west, north, step, step),
            src_nodata=fill,
            tolerance=0.0,  # avoid approximate coordinate transforms along class boundaries
            dst_nodata=fill,
            dst_crs=dst,
            dst_transform=tr,
            resampling=Resampling.nearest if categorical else Resampling.bilinear,
        )
        return out

    n = SIDE // STEP
    footprint = warp(np.ones((n, n), dtype="uint8"), STEP, True).astype(bool)
    require(footprint.any(), "Empty projected footprint.")
    area = abs(tr.a * tr.e - tr.b * tr.d)
    report = dict(
        raw_pair=raw_path.name,
        center=pair["center"],
        bands=LABELS,
        crs_wkt=dst.to_wkt(),
        transform=list(tr)[:6],
        shape=list(shape),
        pixel_m2=area,
        nodata=FILL,
        footprint_pixels=int(footprint.sum()),
        excluded_scl=[0, 1, 3, 8, 9, 10, 11],
        resampling="bilinear reflectance, nearest SCL and masks",
    )
    shared = footprint.copy()
    available = footprint.copy()
    stacks = {}
    for side in NAMES:
        scene = pair[side]
        print(side, scene["id"], flush=True)
        raw = load_raw(raw_path / side, scene, crs, west, north)
        # A 20 m cell needs all contributing native pixels, including all four 10 m ones.
        covered = np.ones((n, n), bool)
        for key, arr in raw.items():
            factor = STEP // BANDS[key][1]
            covered &= (arr != 0).reshape(n, factor, n, factor).all(axis=(1, 3))
        keep = covered & np.isin(raw["scl"], [2, 4, 5, 6, 7])
        require(keep.any(), f"No usable pixels for {side}. Choose a less cloudy date.")
        available &= warp(covered.astype("uint8"), STEP, True).astype(bool)
        projected = warp(keep.astype("uint8"), STEP, True).astype(bool)
        cal = calibration(scene, pair["center"], raw, crs, west, north)
        layers = []
        for key in ORDER[:-1]:
            step = BANDS[key][1]
            factor = STEP // step
            # Remove clouds before interpolation to avoid mixing cloudy neighbours into clear cells.
            ok = keep.repeat(factor, axis=0).repeat(factor, axis=1)
            scaled = raw[key].astype("float32") * cal[key]["scale"] + cal[key]["offset"]
            scaled[~ok] = FILL
            layers.append(warp(scaled, step, False))
        layers.append(warp(raw["scl"], STEP, True).astype("float32"))
        stack = np.stack(layers)
        projected &= np.isfinite(stack).all(axis=0) & (stack != FILL).all(axis=0)
        projected &= np.isin(stack[-1], [2, 4, 5, 6, 7])
        shared &= projected
        stacks[side] = stack
        report[side] = dict(
            id=scene["id"],
            datetime=scene["properties"]["datetime"],
            usable_pixels=int(projected.sum()),
            calibration=cal,
        )
    require(shared.any(), "No common usable pixels. Choose another pair.")
    for stack in stacks.values():
        stack[:, ~shared] = FILL
    report.update(
        covered_pixels=int(available.sum()),
        valid_pixels=int(shared.sum()),
        valid_fraction=float(shared.sum() / footprint.sum()),
        valid_hectares=float(shared.sum() * area / 10000),
        registration="Shared projected grid. Check stable landmarks in alignment.png.",
    )
    return stacks, shared, report, dst, tr


def edges(rgb, mask):
    # Discard borders adjoining masked pixels so clouds do not appear as landmarks.
    gray = rgb.astype("float32").mean(axis=2)
    dy, dx = np.gradient(gray)
    strength = np.hypot(dx, dy)
    inner = np.zeros_like(mask)
    inner[1:-1, 1:-1] = (
        mask[1:-1, 1:-1]
        & mask[1:-1, :-2]
        & mask[1:-1, 2:]
        & mask[2:, 1:-1]
        & mask[:-2, 1:-1]
    )
    if not inner.any():
        return np.zeros_like(mask)
    return inner & (strength > np.percentile(strength[inner], 85))


def save(folder, stacks, shared, report, dst, tr):
    h, w = shared.shape
    base = dict(
        driver="GTiff", width=w, height=h, crs=dst, transform=tr, compress="deflate"
    )
    edge = {}
    for side, stack in stacks.items():
        info = report[side]
        with rio.open(
            folder / (side + ".tif"),
            "w",
            **base,
            count=len(LABELS),
            dtype="float32",
            nodata=FILL,
        ) as out:
            out.write(stack)
            out.descriptions = LABELS
            out.update_tags(
                scene=info["id"],
                acquired=info["datetime"],
                units="B04-B11 surface reflectance, SCL class",
            )
        rgb = np.moveaxis(stack[:3], 0, -1)
        rgb = (255 * np.clip(rgb / 0.30, 0, 1) ** 0.65).astype("uint8")
        edge[side] = edges(rgb, shared)
        Image.fromarray(rgb).save(folder / (side + ".png"))
    with rio.open(
        folder / "valid_mask.tif", "w", **base, count=1, dtype="uint8", nodata=0
    ) as out:
        out.write(shared.astype("uint8"), 1)
        out.set_band_description(1, "1 = valid at both dates")
    Image.fromarray(shared.astype("uint8") * 255).save(folder / "valid_mask.png")
    overlay = (
        np.stack((edge["before"], edge["after"], edge["after"]), axis=2).astype("uint8")
        * 255
    )
    overlay[~shared] = [54, 54, 54]
    Image.fromarray(overlay).resize((w * 3, h * 3), Image.Resampling.NEAREST).save(
        folder / "alignment.png"
    )
    (folder / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


def main():
    source = select_folder()
    require(
        (source / "audit.json").is_file(),
        "Select a Phase 2 pair folder under data/raw.",
    )
    pair = read_json(source / "pair.json")
    stacks, mask, report, dst, tr = align(pair, source)
    parent = ROOT / "data" / "processed"
    parent.mkdir(exist_ok=True, parents=True)
    target = parent / (source.name + "_" + uuid4().hex[:8])
    with TemporaryDirectory(dir=parent) as tmp:
        stage = Path(tmp) / "aligned"
        stage.mkdir()
        save(stage, stacks, mask, report, dst, tr)
        stage.rename(target)
    print(
        f"Common valid pixels: {report['valid_pixels']:,} / {report['footprint_pixels']:,} ({report['valid_fraction']:.2%})"
    )
    print(f"Valid area: {report['valid_hectares']:,.2f} ha at 20 m")
    print("Saved:", target)
    if report["valid_fraction"] < 0.5:
        print("Low usable coverage. Consider another date pair.")
    print("Review alignment.png on stable landmarks before detecting change.")


if __name__ == "__main__":
    try:
        main()
    except (
        KeyError,
        TypeError,
        IndexError,
        ValueError,
        OSError,
        rio.errors.RasterioError,
    ) as error:
        sys.exit(f"Preprocessing stopped: {error}")
