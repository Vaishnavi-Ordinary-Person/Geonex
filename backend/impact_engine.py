"""GeoNex Phase 8. Each run keeps its own 20 m analysis grid and fixed detection settings."""

import csv
import io
import json
import math
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
from typing import Literal

import numpy as np
import rasterio as rio
import shapely
from fastapi import HTTPException, Query
from fastapi.responses import Response
from PIL import Image
from rasterio.features import shapes
from rasterio.warp import transform
from scipy import ndimage
from shapely.geometry import shape, mapping, MultiPolygon, box
from shapely.geometry.polygon import orient
from shapely.affinity import translate

TIFFS = ("change_mask", "NDVI", "MNDWI", "NDBI", "evidence")
DEFAULT_WEIGHTS = (35, 25, 20, 20)
TERMS = ("Vegetation loss", "Water loss", "Possible built-up gain", "All flagged area")
BASES = ("Before NDVI > 0.30", "Before MNDWI > 0", "Usable area", "Usable area")
INDEX = ("", "MNDWI", "MNDWI", "NDVI", "NDVI", "NDBI", "RGB", "Conflict")
RULE = ("", "mndwi", "mndwi", "ndvi", "ndvi", "ndbi", "rgb", "")
IGNORE = 255


def check(condition, message):
    if not condition:
        raise ValueError(message)


def band(score):
    if score is None:
        return "Unavailable"
    for limit, name in [(20, "Minimal"), (40, "Low"), (60, "Moderate"), (80, "High")]:
        if score <= limit:
            return name
    return "Critical"


def priority(terms, weights=DEFAULT_WEIGHTS):
    check(
        len(weights) == 4
        and all(math.isfinite(w) and 0 <= w <= 100 for w in weights)
        and math.isclose(sum(weights), 100, rel_tol=0, abs_tol=1e-7),
        "Enter four nonnegative weights that add up to 100%.",
    )
    parts = []
    for title, basis, (n, d, support), weight in zip(TERMS, BASES, terms, weights):
        reason = None
        if not support:
            reason = "No usable index evidence"
        elif not d:
            reason = "No baseline pixels"
        fraction = None if reason else max(0.0, min(1.0, n / d))
        parts.append(
            dict(
                name=title,
                basis=basis,
                numerator=n,
                denominator=d,
                support=support,
                fraction=fraction,
                requested=weight,
                reason=reason,
            )
        )
    total = sum(p["requested"] for p in parts if p["fraction"] is not None)
    for p in parts:
        active = p["fraction"] is not None and total > 0
        p["effective"] = p["requested"] * 100 / total if active else None
        p["points"] = p["effective"] * p["fraction"] if active else None
    score = (
        min(100.0, math.fsum(p["points"] for p in parts if p["points"] is not None))
        if total
        else None
    )
    return dict(
        value=score,
        band=band(score),
        components=parts,
        renormalized=bool(total and total < 100 - 1e-7),
        note="Custom priority for field review. Weights apply to the entire usable region. No official risk or accuracy estimate is implied.",
    )


def measure(mask, indices):
    valid = mask != IGNORE
    n = int(valid.sum())
    check(n > 0, "There are no usable cells in this run.")

    def count(a):
        return int(np.count_nonzero(a & valid))

    def support(name):
        return count(np.isfinite(indices[name][2]))

    # Use the baseline cutoffs from the detector. Loss pixels have passed its
    # additional transition, conflict and minimum component rules.
    return [
        (count(mask == 3), count(indices["NDVI"][0] > 0.30), support("NDVI")),
        (count(mask == 1), count(indices["MNDWI"][0] > 0), support("MNDWI")),
        (count(mask == 5), n, support("NDBI")),
        (count(mask > 0), n, n),
    ]


def identify(mask):
    """Keep diagonally touching cells together, without crossing class boundaries."""
    groups = np.zeros(mask.shape, dtype="int32")
    offset = 0
    for code in range(1, 8):
        components, n = ndimage.label(
            mask == code, structure=np.ones((3, 3), dtype=np.uint8)
        )
        if n:
            groups[components > 0] = components[components > 0] + offset
            offset += n
    return groups


def polygon_parts(geometry):
    if geometry.is_empty:
        return []
    if geometry.geom_type == "Polygon":
        return [geometry]
    if hasattr(geometry, "geoms"):
        return [p for sub in geometry.geoms for p in polygon_parts(sub)]
    return []


def normalized(geometry):
    if not geometry.is_valid:
        geometry = shapely.make_valid(geometry)
    polys = polygon_parts(geometry)
    check(bool(polys), "A mapped patch could not be polygonized.")
    result = polys[0] if len(polys) == 1 else MultiPolygon(polys)
    if not result.is_valid:
        result = shapely.union_all(polys)
    check(
        result.geom_type in ("Polygon", "MultiPolygon") and result.is_valid,
        "Invalid polygon boundary.",
    )
    return result


def wgs84(geometry):
    # Split around the antimeridian instead of drawing across the world.
    xmin, _, xmax, _ = geometry.bounds
    if xmin < -180 or xmax > 180:
        parts = []
        for k in (-1, 0, 1):
            cut = geometry.intersection(box(-180 + 360 * k, -90, 180 + 360 * k, 90))
            parts.extend(polygon_parts(translate(cut, xoff=-360 * k)))
        geometry = normalized(MultiPolygon(parts))
    rings = [orient(p, sign=1.0) for p in polygon_parts(geometry)]
    return normalized(rings[0] if len(rings) == 1 else MultiPolygon(rings))


def geometries(groups, crs, tr, center):
    # Trace the edges of each 4-connected piece, then join by the 8-connected ID.
    # This preserves corners and holes without creating a self-crossing exterior.
    pieces = defaultdict(list)
    for geom, label in shapes(groups, mask=groups > 0, transform=tr, connectivity=4):
        pieces[int(label)].extend(polygon_parts(normalized(shape(geom))))
    if not pieces:
        return {}
    local = []
    counts = np.bincount(groups.ravel())
    pixel_area = abs(tr.a * tr.e - tr.b * tr.d)
    for label, polys in pieces.items():
        merged = normalized(MultiPolygon(polys))
        check(
            math.isclose(merged.area, counts[label] * pixel_area, rel_tol=1e-7),
            "Polygon area differs from the labeled cells.",
        )
        local.append(merged)

    def project(xy):
        xs, ys = transform(crs, 4326, xy[:, 0], xy[:, 1])
        x = np.asarray(xs)
        if abs(center) > 175:
            x = x + 360 * np.round((center - x) / 360)
        return np.column_stack((x, ys))

    # Retain the corner of every grid cell on long edges before reprojection.
    dense = shapely.segmentize(local, math.sqrt(pixel_area) * 1.001)
    converted = shapely.transform(dense, project)
    return {label: wgs84(normalized(poly)) for label, poly in zip(pieces, converted)}


def mean(values):
    finite = values[np.isfinite(values)]
    return float(finite.mean(dtype=np.float64)) if finite.size else None


def patches(mask, groups, indices, evidence, stats, crs, tr):
    h, w = mask.shape
    geoms = geometries(groups, crs, tr, stats["phase3"]["center"]["lon"])
    items = []
    xs = []
    ys = []
    for label, rect in enumerate(ndimage.find_objects(groups), 1):
        if rect is None:
            continue
        yy, xx = np.nonzero(groups[rect] == label)
        yy += rect[0].start
        xx += rect[1].start
        pixels = int(xx.size)
        code = int(mask[yy[0], xx[0]])
        category = stats["categories"][code]
        geom = geoms[label]
        x, y = tr * (float(xx.mean()) + 0.5, float(yy.mean()) + 0.5)
        xs.append(x)
        ys.append(y)
        delta = {k: mean(arr[2, yy, xx]) for k, arr in indices.items()}
        indicator = INDEX[code]
        if indicator in indices:
            before, after = (mean(b[yy, xx]) for b in indices[indicator][:2])
        else:
            before = after = None
        rgb = mean(evidence["RGB_difference"][yy, xx])
        ssim = mean(evidence["SSIM"][yy, xx])
        water_conflicts = int((evidence["uncertain_water"][yy, xx] > 0).sum())
        threshold = stats["settings"].get(RULE[code])
        if code in (1, 3) and threshold is not None:
            threshold = -threshold
        value = delta.get(indicator, rgb if code == 6 else None)
        intensity = (
            None if value is None else min(1.0, abs(value) / (1 if code == 6 else 2))
        )
        area = pixels * stats["pixel_m2"] / 10000.0
        # A limited intensity bonus avoids assigning a fabricated index to conflicts.
        rank = area if intensity is None else area * (1.0 + intensity)
        props = dict(
            patch=int(yy[0] * w + xx[0]) + 1,
            code=code,
            category=category["category"],
            color=category["color"],
            hectares=area,
            pixels=pixels,
            rank_value=rank,
            indicator=indicator,
            mean_before=before,
            mean_after=after,
            signal=value,
            cutoff=threshold,
            intensity=intensity,
            delta_ndvi=delta["NDVI"],
            delta_mndwi=delta["MNDWI"],
            delta_ndbi=delta["NDBI"],
            mean_rgb=rgb,
            mean_ssim=ssim,
            water_conflicts=water_conflicts,
            col0=int(rect[1].start),
            row0=int(rect[0].start),
            col1=int(rect[1].stop),
            row1=int(rect[0].stop),
            before=stats["phase3"]["before"]["datetime"][:10],
            after=stats["phase3"]["after"]["datetime"][:10],
            run_id=stats["run_id"],
        )
        items.append(
            dict(
                type="Feature",
                id=props["patch"],
                bbox=list(geom.bounds),
                properties=props,
                geometry=mapping(geom),
            )
        )
    if items:
        lon, lat = transform(crs, 4326, xs, ys)
        for i, item in enumerate(items):
            item["properties"].update(longitude=lon[i], latitude=lat[i])
    check(
        sum(f["properties"]["pixels"] for f in items) == stats["changed"]["pixels"],
        "Hotspots do not reconcile with the saved totals.",
    )
    return sorted(items, key=lambda f: (-f["properties"]["rank_value"], f["id"]))


def read_grid(folder):
    stats = json.loads((folder / "stats.json").read_bytes())
    with rio.open(folder / "change_mask.tif") as src:
        mask = src.read(1)
        crs, tr = src.crs, src.transform
        check(
            crs
            and crs.to_dict().get("proj") == "laea"
            and math.isclose(crs.linear_units_factor[1], 1),
            "Expected a Phase 3 equal-area grid in metres.",
        )
    check(
        math.isclose(abs(tr.a * tr.e - tr.b * tr.d), stats["pixel_m2"])
        and list(mask.shape) == stats["phase3"]["shape"]
        and tr.almost_equals(rio.Affine(*stats["phase3"]["transform"]))
        and crs == rio.CRS.from_wkt(stats["phase3"]["crs_wkt"]),
        "Phase 3 grid metadata mismatch.",
    )
    check(
        np.isin(mask, [0, 1, 2, 3, 4, 5, 6, 7, IGNORE]).all()
        and int((mask != IGNORE).sum()) == stats["valid"]["pixels"],
        "Saved validity mask mismatch.",
    )
    for record in stats["categories"]:
        check(
            record["pixels"] == int((mask == record["code"]).sum()),
            "Category counts do not match this run.",
        )
    indices = {}
    for name in TIFFS[1:]:
        with rio.open(folder / (name + ".tif")) as src:
            check(
                src.shape == mask.shape
                and src.crs == crs
                and src.transform.almost_equals(tr),
                "The saved " + name + " grid differs from the change mask.",
            )
            if name == "evidence":
                evidence = {
                    key: src.read(src.descriptions.index(key) + 1, masked=True).filled(
                        np.nan
                    )
                    for key in ("SSIM", "RGB_difference", "uncertain_water")
                }
            else:
                check(
                    src.descriptions
                    == tuple(name + "_" + key for key in ("before", "after", "delta")),
                    "Unrecognized index bands in " + name + ".",
                )
                indices[name] = src.read(masked=True).filled(np.nan)
    return stats, mask, indices, evidence, crs, tr


@lru_cache(maxsize=4)
def compute(folder, signature):
    stats, mask, indices, evidence, crs, tr = read_grid(folder)
    groups = identify(mask)
    terms = measure(mask, indices)
    features = patches(mask, groups, indices, evidence, stats, crs, tr)
    return stats, terms, features


def load(folder):
    try:
        files = [folder / (s + ".tif") for s in TIFFS] + [folder / "stats.json"]
        return compute(
            folder, tuple((p.stat().st_mtime_ns, p.stat().st_size) for p in files)
        )
    except (
        ValueError,
        KeyError,
        IndexError,
        OSError,
        shapely.errors.GEOSException,
    ) as exc:
        raise HTTPException(
            422,
            "Could not verify the saved grids. Reanalyse the saved pair to regenerate the evidence files.",
        ) from exc


def quality(folder, stats):
    r = stats["phase3"]
    val = folder / "validation.json"
    v = json.loads(val.read_bytes()) if val.is_file() else None
    pair = (
        r["before"]["datetime"][:10] < r["after"]["datetime"][:10]
        and r["before"]["id"] != r["after"]["id"]
    )
    return dict(
        distinct_dates=pair,
        common_grid=True,
        registration=r.get("registration"),
        scene_mask="SCL" in r["bands"] and bool(r.get("excluded_scl")),
        bands=all(k in r["bands"] for k in ("B03", "B04", "B08", "B11")),
        usable=r["valid_fraction"],
        validation=(
            None
            if v is None
            else dict(
                samples=v["samples"],
                coverage=v["coverage"],
                declared=v.get("independence_declared", False),
                representative=v.get("representative", "Unverified"),
            )
        ),
    )


def crop(folder, stats, feature, side):
    p = feature["properties"]
    left, top, right, bottom = (p[k] for k in ("col0", "row0", "col1", "row1"))
    with Image.open(folder / (side + ".png")) as img:
        check(
            [img.height, img.width] == stats["phase3"]["shape"],
            "Preview dimensions do not match the grid.",
        )
        size = min(
            max(24, math.ceil(1.45 * max(right - left, bottom - top))),
            img.width,
            img.height,
        )
        x = max(0, min(img.width - size, (right + left - size) // 2))
        y = max(0, min(img.height - size, (bottom + top - size) // 2))
        buf = io.BytesIO()
        img.crop((x, y, x + size, y + size)).save(buf, format="PNG")
    return buf.getvalue()


def select(features, minimum, category):
    return [
        f
        for f in features
        if f["properties"]["pixels"] >= minimum
        and (category == 0 or f["properties"]["code"] == category)
    ]


def install(app, resolve):
    @app.get("/api/results/{key}/impact")
    def report(key: str, weights: str = Query(default="35,25,20,20", max_length=60)):
        """Score the whole analysis. Supply four percentage weights summing to 100."""
        folder = resolve(key)
        stats, terms, features = load(folder)
        try:
            score = priority(terms, [float(v) for v in weights.split(",")])
        except ValueError as exc:
            raise HTTPException(
                422, "Enter four nonnegative weights that add up to 100%."
            ) from exc
        r = stats["phase3"]
        return dict(
            id=folder.name,
            priority=score,
            quality=quality(folder, stats),
            valid=stats["valid"],
            flagged=stats["changed"],
            pixel_m2=stats["pixel_m2"],
            same_image=stats.get("same_image_changed_pixels"),
            settings=stats["settings"],
            categories=stats["categories"],
            before=r["before"]["datetime"],
            after=r["after"]["datetime"],
            center=r["center"],
            roi=r.get("roi"),
            patches=len(features),
            scene_ids=[r[k]["id"] for k in ("before", "after")],
        )

    @app.get("/api/results/{key}/hotspots")
    def hotspots(
        key: str,
        minimum: int = Query(16, ge=1, le=4000000),
        category: int = Query(0, ge=0, le=7),
    ):
        """Filtered ranked features. WGS84 longitude and latitude."""
        _, _, features = load(resolve(key))
        return dict(
            type="FeatureCollection", features=select(features, minimum, category)
        )

    @app.get("/api/results/{key}/impact/export/{kind}")
    def export(
        key: str,
        kind: Literal["geojson", "csv"],
        minimum: int = Query(16, ge=1, le=4000000),
        category: int = Query(0, ge=0, le=7),
    ):
        folder = resolve(key)
        _, _, items = load(folder)
        features = select(items, minimum, category)
        if kind == "geojson":
            media = "application/geo+json"
            payload = json.dumps(
                dict(type="FeatureCollection", features=features), allow_nan=False
            )
        else:
            media = "text/csv"
            buf = io.StringIO()
            names = (
                list(items[0]["properties"])
                if items
                else [
                    "patch",
                    "category",
                    "pixels",
                    "hectares",
                    "longitude",
                    "latitude",
                ]
            )
            writer = csv.DictWriter(buf, fieldnames=names)
            writer.writeheader()
            writer.writerows(f["properties"] for f in features)
            payload = buf.getvalue()
        return Response(
            payload,
            media_type=media,
            headers={
                "Content-Disposition": f'attachment; filename="{folder.name}_min{minimum}_class{category}.{kind}"'
            },
        )

    @app.get("/api/results/{key}/impact/crop/{patch}/{side}.png")
    def preview(key: str, patch: int, side: Literal["before", "after"]):
        folder = resolve(key)
        stats, _, features = load(folder)
        feature = next((item for item in features if item["id"] == patch), None)
        if feature is None:
            raise HTTPException(
                404, "This patch does not exist in the selected analysis."
            )
        try:
            content = crop(folder, stats, feature, side)
        except (OSError, ValueError) as exc:
            raise HTTPException(422, "Saved preview is missing or misaligned.") from exc
        return Response(
            content,
            media_type="image/png",
            headers={"Cache-Control": "private, max-age=3600"},
        )
