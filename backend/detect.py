"""GeoNex phase 4. Run from your project with python backend/detect.py."""

import argparse
import base64
import csv
import json
import math
import sys
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import numpy as np
import rasterio as rio
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
PROCESSED = ROOT / "data" / "processed"
RESULTS = ROOT / "data" / "results"
BANDS = ("B04", "B03", "B02", "B08", "B11", "SCL")
NAMES = (
    "No change detected",
    "Water loss",
    "Water gain",
    "Vegetation loss",
    "Vegetation gain",
    "Possible built-up gain",
    "Appearance only",
    "Uncertain",
)
COLORS = (
    "#8495a6",
    "#fa834c",
    "#34a6ff",
    "#ff4f72",
    "#2cdd91",
    "#b887ff",
    "#f8ce49",
    "#f08beb",
)
DEFAULTS = dict(ndvi=0.20, mndwi=0.15, ndbi=0.20, rgb=0.15, ssim=0.80, min_pixels=4)
FILL = -9999.0
VERSION = "4.0"


def check(condition, message):
    if not condition:
        raise ValueError(message)


def read_report(folder):
    return json.loads((folder / "report.json").read_bytes())


def choose_pair(name):
    if name:
        p = Path(name)
        return p if p.is_dir() else PROCESSED / p.name
    options = sorted(p.parent for p in PROCESSED.glob("*/report.json"))
    check(
        options, "No Phase 3 output in data/processed. Run backend/preprocess.py first."
    )
    if len(options) == 1:
        return options[0]
    for i, p in enumerate(options, 1):
        r = read_report(p)
        print(
            f"{i}. {r['before']['datetime'][:10]} to {r['after']['datetime'][:10]}   "
            f"{r['center']['lat']:.5f}, {r['center']['lon']:.5f}   {p.name}"
        )
    n = int(input("Choose the number of the processed pair: "))
    check(1 <= n <= len(options), "Choose a number in the list.")
    return options[n - 1]


def read_pair(folder):
    r = read_report(folder)
    check(
        datetime.fromisoformat(r["before"]["datetime"].replace("Z", "+00:00"))
        < datetime.fromisoformat(r["after"]["datetime"].replace("Z", "+00:00")),
        "Dates out of order. Re-run Phase 3.",
    )
    with rio.open(folder / "valid_mask.tif", driver="GTiff") as ds:
        crs, tr, shape = ds.crs, ds.transform, ds.shape
        check(
            crs
            and crs.is_projected
            and crs.to_dict().get("proj") == "laea"
            and np.isclose(crs.linear_units_factor[1], 1),
            "Expected the Phase 3 equal-area grid in metres.",
        )
        check(
            ds.count == 1
            and np.prod(shape) <= 4_000_000
            and list(shape) == r["shape"]
            and crs == rio.CRS.from_wkt(r["crs_wkt"])
            and tr.almost_equals(rio.Affine(*r["transform"])),
            "Mask and Phase 3 report describe different grids.",
        )
        mask = ds.read(1)
        check(np.isin(mask, [0, 1]).all(), "Invalid common mask.")
        valid = mask == 1
    area = abs(tr.a * tr.e - tr.b * tr.d)
    check(
        np.isfinite(area) and area > 0 and np.isclose(area, r["pixel_m2"]),
        "Invalid pixel area.",
    )
    check(
        valid.any() and int(valid.sum()) == r["valid_pixels"],
        "Invalid Phase 3 mask count.",
    )
    stacks = []
    for side in ("before", "after"):
        with rio.open(folder / (side + ".tif"), driver="GTiff") as ds:
            check(
                ds.shape == shape and ds.crs == crs and ds.transform.almost_equals(tr),
                f"Wrong grid in {side}.tif. Re-run Phase 3.",
            )
            check(
                ds.descriptions == BANDS
                and ds.tags().get("scene") == r[side]["id"]
                and ds.tags().get("acquired") == r[side]["datetime"],
                f"Band or scene mismatch in {side}.tif.",
            )
            a = ds.read(out_dtype="float32")
            usable = (
                (ds.read_masks() > 0).all(axis=0)
                & np.isfinite(a).all(axis=0)
                & np.isin(a[5], [2, 4, 5, 6, 7])
            )
            check(
                np.array_equal(usable, valid),
                f"{side}.tif disagrees with valid_mask.tif. Re-run Phase 3.",
            )
            a[:, ~valid] = np.nan
            stacks.append(a)
    return r, stacks, valid, crs, tr, area


def ratio(a, b):
    a = np.asarray(a, dtype="float32")
    b = np.asarray(b, dtype="float32")
    d = a + b
    return np.divide(
        a - b, d, out=np.full_like(d, np.nan), where=np.isfinite(d) & (np.abs(d) > 1e-6)
    )


def indices(a):
    red, green, blue, nir, swir, scl = a
    return {
        "NDVI": ratio(nir, red),
        "NDWI": ratio(green, nir),
        "MNDWI": ratio(green, swir),
        "NDBI": ratio(swir, nir),
    }


def rgb01(a):
    # Use a fixed display range on both dates. The indices use unmodified reflectance.
    return np.clip(np.nan_to_num(a[:3]) / 0.30, 0, 1)


def box_sum(a):
    # 7 by 7 window, computed with an integral image.
    padded = np.pad(a.astype("float64"), 3)
    ii = np.pad(padded.cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    return ii[7:, 7:] - ii[:-7, 7:] - ii[7:, :-7] + ii[:-7, :-7]


def appearance(a, b, valid):
    x, y = rgb01(a).astype("float64"), rgb01(b).astype("float64")
    diff = np.abs(x - y).mean(axis=0)
    # Population moments over valid neighbours only. Do not let missing data form edges.
    count = box_sum(valid)

    def mean(z):
        return box_sum(np.where(valid, z, 0)) / np.maximum(count, 1)

    weights = np.array([0.299, 0.587, 0.114])[:, None, None]
    u, v = (x * weights).sum(0), (y * weights).sum(0)
    mu, mv = mean(u), mean(v)
    vu = np.maximum(mean(u * u) - mu * mu, 0)
    vv = np.maximum(mean(v * v) - mv * mv, 0)
    cov = mean(u * v) - mu * mv
    c1, c2 = 0.01**2, 0.03**2
    ssim = ((2 * mu * mv + c1) * (2 * cov + c2)) / (
        (mu * mu + mv * mv + c1) * (vu + vv + c2)
    )
    ssim = np.clip(ssim, -1, 1)
    ssim[(~valid) | (count < 25)] = np.nan
    diff[~valid] = np.nan
    return diff.astype("float32"), ssim.astype("float32")


def remove_small(labels, minimum):
    """Drop same-class components smaller than minimum, with 8-neighbour adjacency."""
    if minimum == 1:
        return
    h, w = labels.shape
    seen = np.zeros_like(labels, dtype=bool)
    for row, col in zip(*np.where((labels > 0) & (labels != 255))):
        if seen[row, col]:
            continue
        code = labels[row, col]
        group = [(int(row), int(col))]
        seen[row, col] = True
        for y, x in group:
            for j in range(max(0, y - 1), min(h, y + 2)):
                for i in range(max(0, x - 1), min(w, x + 2)):
                    if not seen[j, i] and labels[j, i] == code:
                        seen[j, i] = True
                        group.append((j, i))
        if len(group) < minimum:
            for y, x in group:
                labels[y, x] = 0


def detect(before, after, valid, config):
    p, q = indices(before), indices(after)
    maps = {}
    for key in p:
        p[key][~valid] = np.nan
        q[key][~valid] = np.nan
        maps[key] = np.stack([p[key], q[key], q[key] - p[key]])
    diff, ssim = appearance(before, after, valid)
    dv = maps["NDVI"][2]
    dw = maps["MNDWI"][2]
    db = maps["NDBI"][2]
    wet0, wet1 = p["MNDWI"] > 0, q["MNDWI"] > 0
    lose_water = wet0 & (q["MNDWI"] <= 0) & (dw < -config["mndwi"])
    gain_water = wet1 & (p["MNDWI"] <= 0) & (dw > config["mndwi"])
    persistent_water = (wet0 & wet1) | ((before[5] == 6) & (after[5] == 6))
    loss = (dv < -config["ndvi"]) & (p["NDVI"] > 0.30) & ~persistent_water
    gain = (dv > config["ndvi"]) & (q["NDVI"] > 0.30) & ~persistent_water
    built = (
        (db > config["ndbi"]) & (q["NDBI"] > 0) & (q["NDVI"] < 0.30) & ~persistent_water
    )
    visual = (diff > config["rgb"]) & (ssim < config["ssim"])
    # Dark open water can cross MNDWI zero even when no shoreline moved.
    # Ask for a matching SCL or NDWI transition. A contrary SCL water label
    # overrides spectral support. These signals are not independent ground truth.
    w0, w1 = before[5] == 6, after[5] == 6
    support_loss = (~w1) & (w0 | ((p["NDWI"] > 0) & (q["NDWI"] <= 0)))
    support_gain = (~w0) & (w1 | ((q["NDWI"] > 0) & (p["NDWI"] <= 0)))
    uncertain_water = (lose_water & ~support_loss) | (gain_water & ~support_gain)
    uncertain_land = ((loss | gain) & built) | ((w0 | w1) & (gain | loss | built))
    conflict = uncertain_water | (~(lose_water | gain_water) & uncertain_land)
    # First matching rule wins. Keep all independent evidence, including disagreements.
    rules = [
        lose_water & support_loss,
        gain_water & support_gain,
        conflict,
        loss,
        gain,
        built,
        visual,
    ]
    raw = np.select(rules, [1, 2, 7, 3, 4, 5, 6], default=0).astype("uint8")
    raw[~valid] = 255
    labels = raw.copy()
    remove_small(labels, config["min_pixels"])
    labels[~valid] = 255
    evidence = {
        "SSIM": ssim,
        "RGB_difference": diff,
        "water_loss": lose_water,
        "water_gain": gain_water,
        "vegetation_loss": loss,
        "vegetation_gain": gain,
        "built_candidate": built,
        "appearance": visual,
        "uncertain_water": uncertain_water,
        "uncertain": conflict,
        "unfiltered_label": raw,
    }
    return labels, maps, evidence


def summarize(labels, valid, pixel_m2):
    check(
        np.array_equal(labels == 255, ~valid), "Invalid pixels leaked into the result."
    )
    counts = np.bincount(labels[valid], minlength=len(NAMES)).tolist()
    total = int(valid.sum())
    changed = int(((labels > 0) & valid).sum())
    check(
        total > 0
        and len(counts) == len(NAMES)
        and changed + counts[0] == total
        and sum(counts[1:]) == changed,
        "Area reconciliation failed.",
    )

    def measure(n):
        m2 = n * pixel_m2
        return dict(
            pixels=n,
            percent_valid=n * 100 / total,
            m2=m2,
            hectares=m2 / 10000,
            km2=m2 / 1_000_000,
            acres=m2 / 4046.8564224,
        )

    categories = [
        dict(code=i, category=NAMES[i], color=COLORS[i], **measure(n))
        for i, n in enumerate(counts)
    ]
    return dict(
        valid=measure(total),
        changed=measure(changed),
        unchanged=measure(counts[0]),
        excluded_grid_pixels=int((~valid).sum()),
        categories=categories,
    )


def write_maps(path, labels, valid, crs, tr, maps, evidence, stacks):
    h, w = valid.shape
    opts = dict(
        driver="GTiff", crs=crs, transform=tr, height=h, width=w, compress="deflate"
    )
    palette = {i: tuple(bytes.fromhex(c[1:])) for i, c in enumerate(COLORS)}
    with rio.open(
        path / "change_mask.tif", "w", count=1, dtype="uint8", nodata=255, **opts
    ) as f:
        f.write(labels, 1)
        f.set_band_description(1, "Primary change label, 0 stable, 255 excluded")
        f.write_colormap(1, {**palette, 255: (0, 0, 0, 0)})
        f.update_tags(classes=json.dumps(dict(enumerate(NAMES))))

    def save_bands(filename, fields):
        with rio.open(
            path / filename,
            "w",
            count=len(fields),
            dtype="float32",
            nodata=FILL,
            **opts,
        ) as f:
            for i, (name, z) in enumerate(fields.items(), 1):
                f.write(np.where(valid & np.isfinite(z), z, FILL).astype("float32"), i)
                f.set_band_description(i, name)

    save_bands("evidence.tif", evidence)
    for key, arr in maps.items():
        save_bands(
            key + ".tif",
            {key + "_" + tag: z for tag, z in zip(("before", "after", "delta"), arr)},
        )
        # Diverging index preview. Orange is negative and teal is positive.
        delta = arr[2]
        proportion = np.minimum(np.abs(np.nan_to_num(delta)) / 0.40, 1)[..., None]
        ends = np.where((delta > 0)[..., None], [22, 203, 175], [249, 129, 79])
        colors = ((1 - proportion) * [32, 45, 64] + proportion * ends).astype("uint8")
        colors[~np.isfinite(delta)] = [7, 15, 25]
        Image.fromarray(colors).save(path / (key + ".png"))
    for name, stack in zip(("before", "after"), stacks):
        rgb = (np.moveaxis(rgb01(stack), 0, -1) ** 0.65 * 255).astype("uint8")
        rgb[~valid] = [7, 15, 25]
        Image.fromarray(rgb).save(path / (name + ".png"))
    Image.fromarray(labels).save(path / "labels.png")
    base = (rgb.astype("float32") * 0.70).astype("uint8")
    overlay = np.zeros((h, w, 4), dtype="uint8")
    for code in range(1, len(NAMES)):
        overlay[labels == code] = (*palette[code], 255)
        base[labels == code] = palette[code]
    Image.fromarray(overlay).save(path / "overlay.png")
    Image.fromarray(base).save(path / "change_map.png")


def validate_config(settings):
    for name in ("ndvi", "mndwi", "ndbi"):
        check(0 < settings[name] <= 2, f"{name} must be greater than 0 and at most 2.")
    check(
        0 <= settings["rgb"] <= 1 and -1 <= settings["ssim"] <= 1,
        "Invalid RGB or SSIM limit.",
    )
    check(
        isinstance(settings["min_pixels"], int) and settings["min_pixels"] >= 1,
        "Invalid minimum patch size.",
    )


def run(folder, config=None, output_root=RESULTS):
    settings = {**DEFAULTS, **(config or {})}
    validate_config(settings)
    folder = Path(folder)
    r, stacks, valid, crs, tr, area = read_pair(folder)
    print("Analysing", r["before"]["id"], "to", r["after"]["id"], flush=True)
    labels, maps, evidence = detect(*stacks, valid, settings)
    totals = summarize(labels, valid, area)
    # A real same-date negative control with this run's mask and sensitivity.
    control = detect(stacks[0], stacks[0], valid, settings)[0]
    check(
        (control[valid] == 0).all() and (control[~valid] == 255).all(),
        "Same-image check failed.",
    )
    run_id = "run_" + uuid4().hex[:12]
    stats = dict(
        version=VERSION,
        run_id=run_id,
        source=folder.name,
        phase3=r,
        settings=settings,
        pixel_m2=area,
        **totals,
        same_image_changed_pixels=0,
        removed_pixels=int(((evidence["unfiltered_label"] != 0) & (labels == 0)).sum()),
        undefined_delta_pixels={
            k: int((valid & ~np.isfinite(v[2])).sum()) for k, v in maps.items()
        },
        notes=[
            "Candidates require independent validation. No accuracy estimate is available.",
            "MNDWI transitions require support from NDWI or scene classification (SCL). Disagreements are uncertain.",
            "Changed area includes appearance-only and uncertain signals. Small groups are suppressed.",
            "A missing index value cannot trigger its rule. Other available evidence may still apply.",
        ],
    )
    output_root = Path(output_root)
    output_root.mkdir(parents=True, exist_ok=True)
    target = output_root / run_id
    with TemporaryDirectory(dir=output_root) as temp:
        stage = Path(temp) / "results"
        stage.mkdir()
        write_maps(stage, labels, valid, crs, tr, maps, evidence, stacks)
        (stage / "stats.json").write_text(
            json.dumps(stats, indent=2, allow_nan=False), encoding="utf-8"
        )
        with (stage / "areas.csv").open("w", encoding="utf-8", newline="") as f:
            table = csv.DictWriter(f, fieldnames=list(stats["categories"][0]))
            table.writeheader()
            table.writerows(stats["categories"])
        write_report(stage, stats)
        stage.rename(target)
    return target, stats


def main():
    parser = argparse.ArgumentParser(
        description="GeoNex Phase 4 - Sentinel-2 change detection"
    )
    parser.add_argument(
        "pair", nargs="?", help="Processed folder path or name. Omit for menu."
    )
    for k, v in DEFAULTS.items():
        parser.add_argument(
            "--" + k.replace("_", "-"), type=type(v), default=v, help=f"default {v}"
        )
    args = vars(parser.parse_args())
    print("GeoNex  /  Phase 4", flush=True)
    folder = choose_pair(args.pop("pair"))
    print("Selected:", folder.name)
    target, s = run(folder, args)
    for row in s["categories"]:
        print(
            f"{row['category']:<26}{row['pixels']:>8,} px  {row['hectares']:>10,.2f} ha"
        )
    print(
        f"Total flagged (including uncertain pixels): {s['changed']['hectares']:,.2f} ha ({s['changed']['percent_valid']:.3f}% of valid area)"
    )
    print("Same-image control: 0 changed pixels. Area totals verified.")
    print("Open in a browser:", target / "report.html")
    print("Check Phase 3 alignment.png before interpreting candidates.")


def write_report(folder, stats):
    # Inline previews keep the report portable without an API or an internet connection.
    images = {
        k: base64.b64encode((folder / (k + ".png")).read_bytes()).decode("ascii")
        for k in ("before", "after", "overlay", "NDVI", "NDWI", "MNDWI", "NDBI")
    }
    content = json.dumps(dict(stats=stats, images=images), allow_nan=False).replace(
        "<", "\\u003c"
    )
    (folder / "report.html").write_text(
        HTML.replace("__PAYLOAD__", content), encoding="utf-8"
    )


HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>GeoNex | Change report</title>
<style>
*{box-sizing:border-box}
body{margin:0;font:15px/1.45 system-ui,sans-serif;background:#f0f4f7;color:#112339;--muted:#556979;--line:#dae3ea;--teal:#087465}
header{background:#0b182a;color:white}
.wrap{width:min(1140px,94%);margin:auto}
.row,.brand,.tabbar,.tabs,.legend,h2,.stats{display:flex;align-items:center;gap:12px}
.row,h2,.tabbar{justify-content:space-between}
header .row{height:66px}
.brand{font-size:21px;font-weight:700;letter-spacing:-.7px}
.brand small{color:#bdcddd;border-left:1px solid #465267;padding-left:14px;letter-spacing:0;font-weight:450;font-size:14px}
.status{font-size:12px;color:#74e8ce}
h1,h2,p{margin:0}
h1{font-size:clamp(21px,2.5vw,32px);letter-spacing:-1px}
h2{font-size:17px;letter-spacing:-.4px;margin-bottom:14px;justify-content:space-between}
p,summary,.muted{color:var(--muted);font-size:13px}
.heading{padding:24px 0 20px}
.heading p{margin-top:4px}
.grid{display:grid;grid-template-columns:1.45fr 1fr;gap:18px;align-items:start}
section,details{background:white;border:1px solid var(--line);border-radius:14px;overflow:hidden;box-shadow:0 3px 8px #25375304}
aside{display:grid;gap:16px}
aside section,details{padding:20px}
.tabs{gap:4px;flex-wrap:wrap;padding:10px}
button,select,a{font:600 13px system-ui;cursor:pointer;color:#415567;background:white;border:1px solid var(--line);border-radius:7px;padding:8px 10px;text-decoration:none}
button{border-color:transparent}
button:hover,button.active{background:#e0f4ee;color:var(--teal)}
a{background:var(--teal);color:white;padding:10px 16px}
#viewport{position:relative;isolation:isolate;background:#071019;overflow:hidden;display:flex;align-items:center;justify-content:center}
#scene{position:relative;width:min(100%,max(390px,55vh));line-height:0}
#image{width:100%}
#top{position:absolute;left:0;top:0;width:100%;image-rendering:pixelated}
#divider{position:absolute;top:0;height:100%;width:2px;background:white;pointer-events:none}
#divider:after{position:absolute;top:49%;left:50%;transform:translate(-50%,-50%);content:"◀ ▶";font-size:11px;white-space:nowrap;line-height:34px;background:white;border-radius:50%;width:34px;text-align:center}
#stamp,#stamp2{position:absolute;top:12px;background:#0e1c2ed9;padding:8px 11px;border-radius:6px;color:white;font-size:12px}
#stamp{left:12px}#stamp2{right:12px}
.legend{min-height:57px;padding:13px 18px;font-size:13px;justify-content:center;gap:10px}
input{accent-color:var(--teal);width:min(55%,265px)}
.ramp{background:linear-gradient(to right,#f9814f,#202d40,#16cbaf);width:45%;height:10px;border-radius:3px}
.stats{align-items:flex-start;border-bottom:1px solid var(--line);padding-bottom:16px;margin-bottom:13px}
.stats>div{flex:1}
.stats strong{display:block;font-size:clamp(22px,2.1vw,30px);letter-spacing:-1px;line-height:1.3}
.stats span{font-size:14px;color:#42586b;letter-spacing:0}
.stats p{margin-bottom:6px}
.stats div:nth-child(2){border-left:1px solid var(--line);padding-left:18px}
#bar{margin:11px 0 9px;display:flex;border-radius:4px;overflow:hidden;gap:2px;height:9px;background:#eef1f4}
#bar span{min-width:2px}
.cat{font-size:13px;display:grid;align-items:center;grid-template-columns:10px 1fr 83px 63px;gap:9px;padding:7px 0;font-variant-numeric:tabular-nums}
.cat i{height:10px;width:10px;border-radius:3px}
.cat b,.cat span{text-align:right;font-weight:550}
.cat span{color:var(--muted);font-weight:400}
.cat.stable{border-top:1px solid var(--line);margin-top:8px;padding-top:12px}
#foot{margin-top:10px}
details{margin:18px 0 28px}
summary{color:var(--teal);font-weight:650;cursor:pointer}
details p{margin-top:10px;overflow-wrap:anywhere}
.info{border-left:4px solid #50c8ae}
.info b{font-size:14px}
.info p{margin-top:6px}
[hidden]{display:none!important}
@media(max-width:900px){.grid{grid-template-columns:1fr}.heading{flex-wrap:wrap}#scene{width:min(100%,570px)}.stats strong{font-size:28px}}
@media(max-width:500px){.status{display:none}.cat{grid-template-columns:10px 1fr 62px 52px;font-size:12px;gap:6px}aside section{padding:14px}.tabs{gap:2px}button{padding:8px;font-size:12px}.legend{font-size:12px}.stats strong{font-size:23px}.brand small{font-size:13px}#stamp,#stamp2{font-size:11px}}
</style>
</head>
<body>
<header><div class="wrap row"><div class="brand">
<svg viewBox="0 0 32 32" width="32" height="32" aria-hidden="true"><path d="M2 15l14 8 14-8M2 21l14 8 14-8" stroke="#39c6b1" stroke-width="3" fill="none"/><path d="M1 9l15-8 15 8-15 8z" fill="#67efd3"/></svg>
GeoNex <small>Change report</small></div><div class="status">Sentinel-2 &nbsp; / &nbsp; Level-2A</div></div></header>
<main class="wrap">
<div class="heading row"><div><h1 id="dates"></h1><p id="location"></p></div><a id="export" download="areas.csv">Download CSV</a></div>
<div class="grid">
<section>
<div class="tabs" id="tabs"></div>
<div id="viewport">
<div id="scene"><img id="image" alt="Selected satellite layer"><img id="top" alt=""><div id="divider" hidden></div></div>
<div id="stamp"></div><div id="stamp2" hidden></div>
</div>
<div class="legend" id="adjust"><span id="caption"></span><input aria-label="Map adjustment" type="range" value="90" id="slider" min="0" max="100"><span id="value"></span></div>
<div class="legend" id="scale" hidden><span>−0.40</span><span class="ramp"></span><span>+0.40</span></div>
</section>
<aside>
<section><h2>Candidate change<select id="units" aria-label="Area unit"><option value="hectares">ha</option><option value="km2">km²</option><option value="m2">m²</option><option value="acres">acres</option><option value="pixels">pixels</option></select></h2>
<div class="stats"><div><p>Area flagged</p><strong id="total"></strong></div><div><p>Share of valid area</p><strong id="percent"></strong></div></div>
<p id="valid"></p>
<div id="bar"></div>
<div id="cats"></div>
<p id="foot"></p></section>
<section class="info"><b id="noteTitle">Reading the map</b><p id="note"></p></section>
</aside>
</div>
<details><summary>Methods, sources and limits</summary>
<p id="sources"></p><p id="settings"></p><p id="quality"></p>
<p>Each pixel receives a single label. Water transitions take priority when supported by NDWI or the scene classification layer (SCL). Contradictory water labels, unsupported transitions and overlapping vegetation and built-up signals are uncertain. Appearance-only and uncertain signals count toward the flagged total. A patch below the size threshold counts as no detected change.</p>
<p>Verify stable landmarks in the Phase 3 alignment image. Haze, shadows, seasonal growth, bare ground and small registration errors can mimic changes. These are candidate signals. No independent validation has been applied.</p>
</details>
</main>
<script>
const {stats:s,images}=__PAYLOAD__;
const $=id=>document.getElementById(id), r=s.phase3;
const number=(v,n=2)=>v.toLocaleString("en-US",{maximumFractionDigits:n});
const date=side=>new Date(r[side].datetime).toLocaleDateString("en-GB",{day:"numeric",month:"short",year:"numeric",timeZone:"UTC"});
const src=name=>"data:image/png;base64,"+images[name];
$("dates").textContent=date("before")+" → "+date("after");
$("location").textContent=r.center.lat.toFixed(5)+"°, "+r.center.lon.toFixed(5)+"°   ·   "+Math.sqrt(s.pixel_m2).toFixed(0)+" m grid   ·   "+number(r.valid_fraction*100)+"% usable coverage";
$("percent").textContent=number(s.changed.percent_valid,3)+"%";
$("sources").textContent="Modified Copernicus Sentinel-2 data via Earth Search. "+r.before.id+" and "+r.after.id+". Analysis "+s.run_id+".";
const cfg=s.settings;
$("settings").textContent="Thresholds · NDVI change > "+cfg.ndvi+" with higher NDVI > 0.30. MNDWI crosses zero with change > "+cfg.mndwi+". NDBI rise > "+cfg.ndbi+" with positive later NDBI and later NDVI < 0.30. Persistent water is excluded from vegetation and built-up candidates. Other appearance requires normalized RGB difference > "+cfg.rgb+" and 7 × 7 SSIM < "+cfg.ssim+".";
$("quality").textContent=number(s.valid.pixels)+" valid pixels on the common equal-area grid. "+number(s.removed_pixels)+" pixels removed by the small-patch filter. Same-image check passed with zero detections. This checks consistency only.";
const list=s.categories.slice(1).sort((a,b)=>b.pixels-a.pixels);
function updateUnits(){
 const key=$("units").value, unit=$("units").selectedOptions[0].textContent;
 const fmt=c=>number(c[key],key==="km2"?4:2);
 $("total").innerHTML=fmt(s.changed)+" <span>"+unit+"</span>";
 $("valid").textContent=fmt(s.valid)+" "+unit+" analysed · Category shares use all valid pixels";
 $("bar").innerHTML=list.filter(c=>c.pixels).map(c=>'<span style="flex:'+c.pixels+';background:'+c.color+'"></span>').join("");
 $("cats").innerHTML=[...list,s.categories[0]].map(c=>'<div class="cat '+(c.code?"":"stable")+'"><i style="background:'+c.color+'"></i>'+c.category+'<b>'+fmt(c)+'</b><span>'+number(c.percent_valid,3)+'%</span></div>').join("");
 $("foot").textContent="Minimum patch size · "+cfg.min_pixels+" connected pixels ("+number(cfg.min_pixels*s.pixel_m2/10000,4)+" ha)";
}
$("units").onchange=updateUnits;
updateUnits();
const header=Object.keys(s.categories[0]);
const csv=[header.join(","),...s.categories.map(c=>header.map(k=>c[k]).join(","))].join("\r\n");
$("export").href="data:text/csv;charset=utf-8,"+encodeURIComponent(csv);
const notes={
 Changes:"Colours mark candidates on the later image. The total includes uncertain and appearance-only pixels. The bar shows the mix of flagged categories. Check the original dates before interpreting a patch. Cloud and missing pixels are excluded.",
 Compare:"Drag the slider to compare the two dates. Check that stable roads, bridges and buildings line up. Differences in light or season can shift colours.",
 NDVI:"Vegetation greenness from near-infrared and red reflectance. A drop can reflect seasonal growth, stress, harvesting or removal.",
 NDWI:"Water evidence from green and near-infrared reflectance. Use this as a second check on MNDWI transitions.",
 MNDWI:"Water evidence from green and shortwave infrared reflectance. Transitions across zero need support from NDWI or the scene classification layer.",
 NDBI:"Built-up evidence from shortwave and near-infrared reflectance. Dry bare soil can create a similar increase."
};
let layer="Changes";
const sliders={Compare:50,Changes:90};
function adjust(){
 const v=+$("slider").value;
 sliders[layer]=v;
 $("value").textContent=v+"%";
 $("top").style.opacity=layer==="Compare"?1:v/100;
 $("top").style.clipPath=layer==="Compare"?"inset(0 "+(100-v)+"% 0 0)":"none";
 $("divider").style.left=v+"%";
}
function select(name){
 layer=name;
 const compare=name==="Compare", index=!(name in sliders);
 for(const b of $("tabs").children)b.classList.toggle("active",b.textContent===name);
 $("image").src=src(index?name:"after");
 $("top").hidden=index;
 $("stamp").textContent=index?name+" · After − before":compare?date("before"):"Detected changes";
 $("stamp2").hidden=!compare; $("stamp2").textContent=date("after");
 $("divider").hidden=!compare;$("scale").hidden=!index;$("adjust").hidden=index;
 if(!index){
  $("top").src=src(compare?"before":"overlay");
  $("caption").textContent=compare?"Split position":"Layer opacity";
  $("slider").value=sliders[name];adjust();
 }
 $("noteTitle").textContent=index?name+" difference":"Reading the map";
 $("note").textContent=notes[name]+(index?" Orange shows a decrease and teal shows an increase. Colours saturate at ±0.40. Missing or undefined values are black.":"");
}
for(const name of Object.keys(notes)){
 const b=document.createElement("button");b.textContent=name;b.onclick=()=>select(name);$("tabs").append(b);
}
$("slider").oninput=adjust;
select("Changes");
</script>
</body></html>"""


if __name__ == "__main__":
    try:
        main()
    except (
        OSError,
        KeyError,
        ValueError,
        TypeError,
        EOFError,
        rio.errors.RasterioError,
    ) as error:
        sys.exit(f"Phase 4 stopped: {error}")
