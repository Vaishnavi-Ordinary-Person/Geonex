"""GeoNex reporting. The web answers and PDF use the same verified saved observations."""

import io
import json
import math
import re
from datetime import date
from pathlib import Path
from threading import Lock

import numpy as np
from fastapi import HTTPException, Query
from fastapi.responses import Response
from PIL import Image
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.lib.utils import simpleSplit

import impact_engine as impact
import reference_validation as reference

FONT_DIR = Path(__file__).resolve().parent / "fonts"
RENDER_LOCK = Lock()
DEFAULTS = ",".join(map(str, impact.DEFAULT_WEIGHTS))
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
CHECKS = {
    1: "Check river levels or tides on both dates. Compare the shoreline with independent images taken at similar water levels.",
    2: "Compare the shoreline at similar tides and rainfall levels. Review shadows on dark surfaces before attributing new water.",
    3: "Check harvest timing, rainfall and haze. Compare additional clear images from the same season before attributing permanent loss.",
    4: "Check rainfall, crop cycles and haze. Compare other clear observations from the same season before interpreting greening as forest growth.",
    5: "Compare independent high-resolution imagery or site records. Bare soil and bright roofs can produce similar signals.",
    6: "Inspect shadows and haze. Verify that stable roads or buildings line up on both dates before attributing a physical change.",
    7: "Check shoreline position, cloud edges and shadows on both dates. Use independent imagery or a field visit to resolve conflicting signals.",
    0: "Check the usable footprint and both dates. Review stable landmarks and sample the region independently for changes the detector may have missed.",
}


def short_date(raw):
    d = date.fromisoformat(raw[:10])
    return f"{d.day:02d} {MONTHS[d.month-1]} {d.year}"


def pct(fraction):
    return (
        "N/A"
        if fraction is None
        else f"{fraction * 100:.3f}".rstrip("0").rstrip(".") + "%"
    )


def metric(value, digits=2):
    return "N/A" if value is None else f"{value:,.{digits}f}"


def signed(x):
    return "N/A" if x is None else f"{x:+.4f}"


def coords(lat, lon):
    return f"{abs(lat):.5f}°{'S' if lat < 0 else 'N'}, {abs(lon):.5f}°{'W' if lon < 0 else 'E'}"


def pdf_issue(folder, s):
    for name in ["before.png", "after.png", "change_map.png"] + [
        f"{k}.tif" for k in impact.TIFFS
    ]:
        if not (folder / name).is_file():
            return (
                f"Missing {name}. Reanalyse the saved pair to rebuild the report files."
            )
        if name.endswith(".png"):
            try:
                with Image.open(folder / name, formats=["PNG"]) as im:
                    if [im.height, im.width] != s["phase3"]["shape"]:
                        raise ValueError
                    im.verify()
            except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
                return f"The {name} preview is damaged or misaligned. Reanalyse the saved pair."
    # Check the saved map against the detector palette and its source pixels.
    try:
        mask = reference.load_grid(folder)
        with Image.open(folder / "after.png") as later, Image.open(
            folder / "change_map.png"
        ) as saved:
            expected = (
                np.asarray(later.convert("RGB"), dtype="float32") * 0.70
            ).astype("uint8")
            for row in s["categories"][1:]:
                expected[mask == row["code"]] = tuple(
                    bytes.fromhex(row["color"].lstrip("#"))
                )
            if not np.array_equal(expected, np.asarray(saved.convert("RGB"))):
                return "The change_map.png preview does not match this run. Reanalyse the saved pair."
    except (OSError, KeyError, ValueError, TypeError, IndexError):
        return (
            "Cannot verify change_map.png against the saved grid. Reanalyse this pair."
        )
    return None


def validation(folder, s, mask):
    file = folder / "validation.json"
    if not file.is_file():
        return (
            None,
            "No reference labels were submitted for this run. Accuracy, precision, recall, F1 and IoU are unavailable.",
        )
    try:
        v = json.loads(file.read_bytes())
        ref = v["reference_id"]
        schema = v["schema_name"]
        if (
            not re.fullmatch(r"[0-9a-f]{32}", ref)
            or schema not in ("categories", "binary")
            or v["run_id"] != folder.name
            or v["settings"] != s["settings"]
            or v["scenes"] != [s["phase3"][k]["id"] for k in ("before", "after")]
        ):
            raise ValueError
        labels = reference.read_png(
            (folder / "references" / ref / "reference.png").read_bytes(),
            mask.shape,
            folder.name,
            schema,
        )
        labels, _ = reference.screen(mask, labels, schema, s["categories"])
        values = reference.evaluate(mask, labels, schema, s["categories"])
        if any(v.get(k) != n for k, n in values.items()):
            raise ValueError
        keys = (
            "samples",
            "coverage",
            "accuracy",
            "precision",
            "recall",
            "F1",
            "IoU",
            "TP",
            "TN",
            "FP",
            "FN",
            "category_accuracy",
        )
        verified = {k: values[k] for k in keys if k in values}
        verified.update(
            schema_name=schema,
            reference_id=ref,
            declared=v.get("independence_declared") is True,
        )
        declared = (
            "The reviewer declared independence."
            if verified["declared"]
            else "No independence declaration was recorded."
        )
        return (
            verified,
            f"{values['samples']:,} reference pixels cover {pct(values['coverage'])} of usable cells. {declared} Representativeness is unverified. Scores apply only to this sample.",
        )
    except (OSError, TypeError, KeyError, ValueError, AttributeError, HTTPException):
        return (
            None,
            "The latest reference submission could not be matched to this run and its saved labels. Scores are withheld. Review the labels before using these results.",
        )


def evidence(p, settings):
    if not p:
        return "No connected patch passed the saved detection rules. A small or obscured change may still have escaped detection."
    code = p["code"]
    if code == 7:
        return f"Signals disagreed. {p['water_conflicts']:,} of {p['pixels']:,} pixels lacked consistent water-transition evidence. The remaining pixels had conflicting land or water indicators."
    if code == 6:
        return f"Mean RGB difference was {metric(p['mean_rgb'],4)} and mean structural similarity was {metric(p['mean_ssim'],4)}. Each pixel exceeded {settings['rgb']:g} for RGB difference and fell below {settings['ssim']:g} for similarity."
    test = "below" if code in (1, 3) else "above"
    rule = {
        1: "Water loss also required a downward crossing of zero and supporting water evidence.",
        2: "Water gain also required an upward crossing of zero and supporting water evidence.",
        3: "Earlier NDVI exceeded 0.30.",
        4: "Later NDVI exceeded 0.30.",
        5: "Later NDBI was positive and later NDVI was below 0.30.",
    }[code]
    return f"Mean {p['indicator']} went from {metric(p['mean_before'],3)} to {metric(p['mean_after'],3)}. The mean change was {signed(p['signal'])}. Each pixel had a change {test} {p['cutoff']:+g}. {rule}"


def patch_summary(p):
    if p is None:
        return "No patch passed the saved rules."
    return f"{p['category']} covered {metric(p['hectares'])} ha ({p['pixels']:,} pixels) around {coords(p['latitude'],p['longitude'])}."


def make_brief(folder, weights=DEFAULTS, patch=None):
    s, terms, features = impact.load(folder)
    try:
        priority = impact.priority(terms, tuple(float(w) for w in weights.split(",")))
    except ValueError as exc:
        raise HTTPException(
            422, "Choose four nonnegative weights totalling 100%."
        ) from exc
    r = s["phase3"]
    mask = reference.load_grid(folder)
    categories = s["categories"]
    valid = s["valid"]["pixels"]
    changed = s["changed"]["pixels"]
    if not (
        s["run_id"] == folder.name
        and r["valid_pixels"] == valid
        and r["footprint_pixels"] >= valid > 0
        and math.isclose(r["valid_fraction"], valid / r["footprint_pixels"])
        and [c["code"] for c in categories] == list(range(8))
        and [c["pixels"] for c in categories]
        == np.bincount(mask[mask != 255], minlength=8).tolist()
        and changed == sum(c["pixels"] for c in categories[1:])
        and valid == changed + s["unchanged"]["pixels"]
        and all(
            math.isclose(c["hectares"], c["pixels"] * s["pixel_m2"] / 10000)
            and math.isclose(c["percent_valid"], 100 * c["pixels"] / valid)
            for c in categories + [s["valid"], s["changed"], s["unchanged"]]
        )
    ):
        raise HTTPException(
            422, "The saved totals or grid disagree. Reanalyse the saved pair."
        )
    by_area = sorted(
        (f["properties"] for f in features), key=lambda p: (-p["pixels"], p["patch"])
    )
    largest = by_area[0] if by_area else None
    focus = largest
    if patch is not None:
        focus = next((p for p in by_area if p["patch"] == patch), None)
        if focus is None:
            raise HTTPException(
                404, "This hotspot does not belong to the selected run."
            )
    roi = r.get("roi")
    pos = (
        coords((roi[1] + roi[3]) / 2, (roi[0] + roi[2]) / 2)
        if roi
        else coords(r["center"]["lat"], r["center"]["lon"])
    )
    val, val_note = validation(folder, s, mask)
    major = max(categories[1:], key=lambda c: c["pixels"])
    if changed:
        dominant = {6: "Appearance-only signals", 7: "Uncertain signals"}.get(
            major["code"], major["category"]
        )
        headline = f"{dominant} accounted for {metric(major['hectares'])} ha, or {pct(major['pixels']/changed)} of the flagged area."
    else:
        headline = "The detector found no changes at the saved thresholds. Subtle changes and changes outside the usable area may still exist."
    screened = r["footprint_pixels"] - valid
    summary = f"GeoNex flagged {metric(s['changed']['hectares'])} ha ({pct(changed/valid)} of usable land and water). {headline}"
    coverage = f"{valid:,} of {r['footprint_pixels']:,} footprint pixels passed screening on both dates. The screen excluded {screened:,} pixels."
    warning = (
        "Less than half the footprint was usable. Choose a clearer pair before drawing conclusions."
        if r["valid_fraction"] < 0.5
        else ""
    )
    if not warning and s.get("same_image_changed_pixels", 0):
        warning = "The same-image control flagged pixels. Review the detector before interpreting this run."
    elapsed = (
        date.fromisoformat(r["after"]["datetime"][:10])
        - date.fromisoformat(r["before"]["datetime"][:10])
    ).days
    if elapsed <= 0 or r["before"]["id"] == r["after"]["id"]:
        raise HTTPException(
            422, "A report requires two distinct observations in chronological order."
        )
    # Warn if the calendar dates differ by more than two months of the year.
    if not warning and abs(math.remainder(elapsed, 365.2425)) > 62:
        warning = "The acquisition dates fall at different times of year. Compare similar seasons to check for seasonal effects."
    signal = evidence(focus, s["settings"])
    recommendation = CHECKS[focus["code"] if focus else 0]
    exclusions = ", ".join(
        p["name"].lower() for p in priority["components"] if p["reason"]
    )
    if priority["value"] is None:
        adjustment = (
            "No available component has a positive weight. The score is unavailable."
        )
    elif priority["renormalized"]:
        adjustment = f"Excluded {exclusions} because baseline or index evidence was missing. Remaining weights were rescaled to 100%."
    elif exclusions:
        adjustment = f"Unavailable components with zero weight include {exclusions}."
    else:
        adjustment = "All four components have usable evidence. The applied weights match the requested weights."
    applied = ", ".join(
        row["name"].lower() + " " + pct(row["effective"] / 100)
        for row in priority["components"]
        if row["effective"]
    )
    equation = (
        (
            " The applied weights were "
            + applied
            + ". Contributions equal weight times the observed fraction."
        )
        if applied
        else ""
    )
    score_explanation = f"{metric(priority['value'])} / 100 ({priority['band']}). {adjustment}{equation} The score sets review priorities. It cannot establish damage or predict risk."
    validated = val_note
    if val:
        validated += (
            f" Sample accuracy was {pct(val['accuracy'])} and F1 was {pct(val['F1'])}."
        )
    qs = [
        [
            "What changed?",
            summary
            + f" {metric(categories[6]['hectares']+categories[7]['hectares'])} ha had appearance-only or uncertain signals.",
        ],
        [
            "Where is the largest hotspot?",
            patch_summary(largest)
            + (
                " The report highlights your selected patch separately."
                if focus != largest
                else ""
            ),
        ],
        ["What evidence supports this result?", signal],
        [
            "How much of the area was usable?",
            (
                warning
                + " "
                + coverage
                + " Screening can miss thin clouds, haze and shadows."
            ).strip(),
        ],
        ["How was the impact score calculated?", score_explanation],
        ["How accurate is the analysis?", validated],
        ["What should I check in the field?", recommendation],
    ]
    return dict(
        id=folder.name,
        source=s["source"],
        detector=s["version"],
        dates=[short_date(r[k]["datetime"]) for k in ("before", "after")],
        scenes=[r[k]["id"] for k in ("before", "after")],
        position=pos,
        roi=roi,
        grid=r["shape"],
        pixel_m2=s["pixel_m2"],
        bands=r["bands"],
        excluded_scl=r["excluded_scl"],
        same_image=s.get("same_image_changed_pixels"),
        coverage=r["valid_fraction"],
        footprint=r["footprint_pixels"],
        settings=s["settings"],
        categories=categories,
        flagged=s["changed"],
        valid=s["valid"],
        priority=priority,
        adjustment=adjustment,
        largest=largest,
        focus=focus,
        top=by_area[:5],
        patches=len(by_area),
        headline=headline,
        summary=summary,
        coverage_text=coverage,
        warning=warning,
        evidence=signal,
        check=recommendation,
        validation=val,
        validation_note=val_note,
        answers=qs,
        pdf_issue=pdf_issue(folder, s),
    )


def install(app, resolve):
    def get(key, weights, patch):
        folder = resolve(key)
        try:
            return folder, make_brief(folder, weights, patch)
        except (
            OSError,
            TypeError,
            ValueError,
            KeyError,
            IndexError,
            ZeroDivisionError,
        ) as exc:
            raise HTTPException(
                422,
                "The saved analysis is incomplete or incompatible. Reanalyse the saved pair.",
            ) from exc

    @app.get("/api/results/{key}/brief")
    def brief(
        key: str,
        weights: str = Query(DEFAULTS, max_length=60),
        patch: int | None = Query(None, ge=1),
    ):
        """Local, rule-based observations and answers from a single saved analysis."""
        return get(key, weights, patch)[1]

    @app.get(
        "/api/results/{key}/export/pdf",
        response_class=Response,
        responses={200: {"content": {"application/pdf": {}}}},
    )
    def export_pdf(
        key: str,
        weights: str = Query(DEFAULTS, max_length=60),
        patch: int | None = Query(None, ge=1),
    ):
        """Render a three-page environmental change report from the saved grids."""
        folder, brief = get(key, weights, patch)
        if brief["pdf_issue"]:
            raise HTTPException(422, brief["pdf_issue"])
        try:
            with RENDER_LOCK:
                payload = render(folder, brief)
        except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
            raise HTTPException(
                422,
                "The report could not be generated. Check the saved imagery and Phase 9 font files.",
            ) from exc
        filename = (
            f"GeoNex_{folder.name}" + (f"_patch{patch}" if patch else "") + ".pdf"
        )
        return Response(
            payload,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "Cache-Control": "no-store",
            },
        )


W, H = A4
M = 34
R = W - M
B = R - M
NAVY = "#0C1C30"
INK = "#10263C"
MUTED = "#496279"
TEAL = "#006D63"
MINT = "#65E3C7"
PALE = "#E7F7F3"
LINE = "#D8E3E9"
PAPER = "#F1F5F8"
WHITE = "#FFFFFF"
GOLD = "#8B4F00"


class Page:
    """Layout in points, measured from the top of a portrait A4 page."""

    def __init__(self, c, d, number, section, title):
        self.c = c
        self.d = d
        self.rect(0, 0, W, 52, NAVY)
        self.poly(
            [(M, 25), (M + 12, 31), (M + 24, 25), (M + 24, 28), (M + 12, 34), (M, 28)],
            "#2BC6B1",
        )
        self.poly(
            [(M, 31), (M + 12, 37), (M + 24, 31), (M + 24, 34), (M + 12, 40), (M, 34)],
            "#2BC6B1",
        )
        self.poly([(M, 20), (M + 12, 14), (M + 24, 20), (M + 12, 26)], MINT)
        self.text(M + 32, 15, "GeoNex", 16, WHITE, True)
        self.text(R, 20, section.upper(), 9, MINT, True, right=True)
        self.text(M, 69, title, 25, INK, True)
        self.text(M, 106, "   /   ".join(d["dates"]), 10, TEAL, True)
        self.text(
            R,
            106,
            ("Selected region" if d["roi"] else "5 km crop")
            + "   ·   "
            + d["position"],
            9.5,
            MUTED,
            right=True,
        )
        self.line(M, 805, R)
        self.text(M, 816, "GeoNex   /   " + d["id"], 8, MUTED, True)
        self.text(
            R, 816, f"Sentinel-2 L2A     /     {number} of 3", 8, MUTED, right=True
        )

    def text(self, x, t, s, size=10, color=INK, bold=False, right=False, limit=None):
        s = str(s)
        name = "GeoBold" if bold else "GeoText"
        length = pdfmetrics.stringWidth(s, name, size)
        if limit and length > limit:
            size *= limit / length
            if size < 7:
                raise ValueError("Text does not fit the report column")
        self.c.setFont(name, size)
        self.c.setFillColor(HexColor(color))
        draw = self.c.drawRightString if right else self.c.drawString
        draw(x, H - t - size, s)

    def para(
        self, x, t, s, width, size=10, leading=14, color=MUTED, bold=False, lines=4
    ):
        for _ in range(6):
            words = simpleSplit(s, "GeoBold" if bold else "GeoText", size, width)
            if len(words) <= lines:
                break
            size -= 0.35
        if len(words) > lines or size < 7:
            raise ValueError("Paragraph does not fit the report section")
        for n, row in enumerate(words):
            self.text(x, t + leading * n, row, size, color, bold, limit=width)

    def rect(self, x, t, w, h, color):
        self.c.setFillColor(HexColor(color))
        self.c.rect(x, H - t - h, w, h, fill=1, stroke=0)

    def line(self, x, t, end, color=LINE, weight=0.6):
        self.c.setLineWidth(weight)
        self.c.setStrokeColor(HexColor(color))
        self.c.line(x, H - t, end, H - t)

    def poly(self, points, color):
        p = self.c.beginPath()
        p.moveTo(points[0][0], H - points[0][1])
        for x, y in points[1:]:
            p.lineTo(x, H - y)
        p.close()
        self.c.setFillColor(HexColor(color))
        self.c.drawPath(p, fill=1, stroke=0)

    def img(self, file, x, y, sz):
        self.c.drawImage(
            ImageReader(file),
            x,
            H - y - sz,
            sz,
            sz,
            preserveAspectRatio=True,
            anchor="c",
        )

    def tag(self, x, t, name):
        self.text(x, t, name.upper(), 8.3, TEAL, True)

    def heading(self, x, t, txt):
        self.text(x, t, txt, 14, INK, True)

    def box(self, x, y, w, h, label, txt, caution=False):
        self.rect(x, y, w, h, "#FFF3DD" if caution else PALE)
        self.rect(x, y, 3, h, "#EFA836" if caution else TEAL)
        self.text(x + 13, y + 9, label, 10, GOLD if caution else TEAL, True)
        self.para(x + 13, y + 25, txt, w - 25, 9.5, 13, INK, lines=2)


def overview(c, folder, d):
    p = Page(c, d, 1, "01    /    Observations", "Satellite change report")
    s = d["priority"]
    p.rect(M, 137, B, 76, PALE)
    p.rect(M, 137, 3, 76, TEAL)
    for x, label, note, sub in [
        (
            M + 14,
            "Flagged area",
            metric(d["flagged"]["hectares"]) + " ha",
            pct(d["flagged"]["pixels"] / d["valid"]["pixels"]) + " of usable area",
        ),
        (
            M + 197,
            "Usable coverage",
            pct(d["coverage"]),
            metric(d["valid"]["hectares"]) + " ha analysed",
        ),
        (
            M + 376,
            "Impact score",
            metric(s["value"]) + " / 100" if s["value"] is not None else "N/A",
            (
                s["band"] + " priority"
                if s["value"] is not None
                else "No weighted evidence"
            ),
        ),
    ]:
        p.tag(x, 147, label)
        p.text(x, 162, note, 18.5, INK, True)
        p.text(x, 189, sub, 9, MUTED)
    for x in (M + 181, M + 360):
        p.rect(x, 150, 0.7, 49, "#AEDDD1")
    sz = (B - 13) / 2
    for i, key in enumerate(["before", "after"]):
        x = M + i * (sz + 13)
        p.text(x, 231, key.title(), 10, INK, True)
        p.text(x + sz, 231, d["dates"][i], 9, MUTED, right=True)
        p.img(str(folder / (key + ".png")), x, 250, sz)
    p.text(
        M,
        517,
        "True colour   /   Shared grid   /   Dark blue marks excluded cells.",
        8.4,
        MUTED,
    )
    p.heading(M, 545, "Area by category")
    p.text(
        R,
        549,
        f"{d['flagged']['pixels']:,} flagged pixels",
        9.5,
        TEAL,
        True,
        right=True,
    )
    x = M
    if d["flagged"]["pixels"]:
        for row in d["categories"][1:]:
            w = B * row["pixels"] / d["flagged"]["pixels"]
            if w:
                p.rect(x, 570, w, 6, row["color"])
            x += w
    else:
        p.rect(M, 570, B, 6, LINE)
    for col in range(2):
        x = M + col * (sz + 13)
        p.text(x, 587, "CLASS", 8, MUTED, True)
        p.text(x + sz - 58, 587, "PIXELS", 8, MUTED, True, right=True)
        p.text(x + sz, 587, "HA", 8, MUTED, True, right=True)
        for j, row in enumerate(
            (d["categories"][1:] + d["categories"][:1])[4 * col : 4 * col + 4]
        ):
            y = 608 + j * 23
            p.rect(x, y + 2, 8, 8, row["color"])
            p.text(x + 14, y, row["category"], 9.2, INK, limit=139)
            p.text(x + sz - 58, y, f"{row['pixels']:,}", 9.2, MUTED, right=True)
            p.text(x + sz, y, metric(row["hectares"]), 9.2, INK, True, right=True)
            p.line(x, y + 17, x + sz)
    p.para(M, 709, d["headline"], B, 10.2, 14, INK, True, lines=2)
    if d["warning"]:
        p.para(M, 746, d["warning"], B, 10, 14, GOLD, True, lines=2)
    else:
        p.para(
            M,
            744,
            "The flagged total includes uncertain and appearance-only signals. Each usable pixel has one class. Two observations alone cannot establish the cause or permanence of a change.",
            B,
            9.6,
            13,
            lines=3,
        )
    c.showPage()


def map_panel(p, folder, x, y, size):
    d = p.d
    p.img(str(folder / "change_map.png"), x, y, size)
    h, w = d["grid"]
    step = size / max(w, h)
    left = x + (size - w * step) / 2
    top = y + (size - h * step) / 2
    focus = d["focus"]
    if focus:
        box = (
            left + step * focus["col0"],
            H - top - step * focus["row1"],
            (focus["col1"] - focus["col0"]) * step,
            (focus["row1"] - focus["row0"]) * step,
        )
        for col, stroke in [(NAVY, 2.9), (WHITE, 1.4)]:
            p.c.setStrokeColor(HexColor(col))
            p.c.setLineWidth(stroke)
            p.c.rect(*box, fill=0, stroke=1)
    # A measured scale for this equal-area analysis grid, independent of browser zoom.
    bar = 1000 * step / math.sqrt(d["pixel_m2"])
    edge = y + size + 15
    p.line(x, edge, x + bar, INK, 1.4)
    for pos in (x, x + bar / 2, x + bar):
        p.rect(pos, edge - 4, 1, 5, INK)
    p.text(x + bar + 6, edge - 7, "1 km", 8, MUTED)
    p.text(
        x + size,
        edge - 7,
        "North up   /   " + f"{math.sqrt(d['pixel_m2']):g} m grid",
        8,
        MUTED,
        right=True,
    )


def hotspots(c, folder, d):
    p = Page(c, d, 2, "02    /    Spatial evidence", "Hotspot evidence")
    focus = d["focus"]
    p.tag(M, 139, "Change map")
    map_panel(p, folder, M, 159, 275)
    x = M + 295
    width = B - 295
    if focus:
        title = (
            "Largest patch"
            if focus["patch"] == d["largest"]["patch"]
            else "Selected patch"
        )
        p.tag(x, 139, f"{title}   /   {focus['patch']}")
        p.rect(x, 164, 11, 11, focus["color"])
        p.text(x + 18, 159, focus["category"], 14, INK, True, limit=width - 18)
        p.text(
            x,
            184,
            metric(focus["hectares"]) + f" ha   /   {focus['pixels']:,} pixels",
            10,
            INK,
            True,
        )
        p.text(x, 200, coords(focus["latitude"], focus["longitude"]), 9, MUTED)
        sz = (width - 8) / 2
        for i, side in enumerate(("before", "after")):
            img = impact.crop(
                folder, {"phase3": {"shape": d["grid"]}}, {"properties": focus}, side
            )
            ix = x + i * (sz + 8)
            p.img(io.BytesIO(img), ix, 225, sz)
            p.text(ix, 342, d["dates"][i], 8.5, MUTED, True)
        p.para(x, 365, d["evidence"], width, 9.4, 13, INK, lines=7)
    else:
        p.tag(x, 139, "Detection outcome")
        p.heading(x, 163, "No patches detected")
        p.para(x, 194, d["evidence"], width, 10, 14, lines=6)
        p.para(
            x,
            294,
            "The map shows the later observation. No patch meets the saved rules, so there is no hotspot crop or centroid to display.",
            width,
            10,
            14,
            lines=6,
        )
    p.para(
        M,
        465,
        (
            "Colours match the classes on page 1. The white box bounds the patch. Crops include its surroundings. Measurements use only the patch pixels."
            if focus
            else "All usable pixels were classified as no change detected under these settings."
        ),
        B,
        9,
        12,
        lines=2,
    )
    p.heading(M, 505, "Largest patches by area")
    p.text(R, 509, f"{d['patches']:,} patches in total", 9.5, TEAL, True, right=True)
    p.rect(M, 531, B, 22, PAPER)
    for pos, label, align in [
        (M + 9, "ID", False),
        (M + 66, "CLASS", False),
        (M + 236, "CENTROID", False),
        (R - 77, "PIXELS", True),
        (R - 9, "HA", True),
    ]:
        p.text(pos, 537, label, 8, MUTED, True, right=align)
    for i, r in enumerate(d["top"]):
        y = 560 + i * 22
        p.text(M + 9, y, r["patch"], 9, MUTED)
        p.rect(M + 66, y + 2, 8, 8, r["color"])
        p.text(M + 80, y, r["category"], 9, INK)
        p.text(M + 236, y, coords(r["latitude"], r["longitude"]), 8.6, MUTED)
        p.text(R - 77, y, f"{r['pixels']:,}", 9, INK, right=True)
        p.text(R - 9, y, metric(r["hectares"]), 9, INK, True, right=True)
        p.line(M, y + 16, R)
    if not d["top"]:
        p.text(M + 9, 563, "No patches to rank.", 10, MUTED)
    p.para(
        M,
        679,
        "Patches group same-class pixels that touch at an edge or corner. The table includes up to five patches from the full analysis, regardless of explorer filters. A centroid can lie outside an irregular patch.",
        B,
        9,
        12,
        lines=3,
    )
    p.box(M, 726, B, 63, "What to verify", d["check"], True)
    c.showPage()


def methods(c, d):
    p = Page(c, d, 3, "03    /    Interpretation", "Score and validation")
    score = d["priority"]
    p.heading(M, 140, "Impact score")
    result = (
        (metric(score["value"]) + " / 100   ·   " + score["band"])
        if score["value"] is not None
        else "Unavailable"
    )
    p.text(R, 140, result, 13, TEAL, True, right=True)
    p.para(
        M,
        167,
        "This custom score helps prioritise field review. It cannot establish environmental harm or predict future risk. Points equal each share multiplied by its applied percentage weight.",
        B,
        9.4,
        13,
        lines=2,
    )
    p.rect(M, 205, B, 21, PAPER)
    cols = [M + 9, M + 258, M + 325, M + 392, M + 461, R - 9]
    for i, label in enumerate(
        ["COMPONENT", "PIXELS / BASE", "SHARE", "REQUESTED", "APPLIED", "POINTS"]
    ):
        p.text(cols[i], 211, label, 7.9, MUTED, True, right=i > 0)
    for j, row in enumerate(score["components"]):
        y = 234 + j * 21
        items = [
            row["name"],
            f"{row['numerator']:,} / {row['denominator']:,}",
            pct(row["fraction"]),
            pct(row["requested"] / 100),
            pct(row["effective"] / 100 if row["effective"] is not None else None),
            metric(row["points"], 3),
        ]
        for i, value in enumerate(items):
            p.text(
                cols[i],
                y,
                value,
                8.7 if i else 9,
                INK if i != 5 else TEAL,
                i == 5,
                right=i > 0,
            )
        p.line(M, y + 15, R)
    p.para(M, 323, d["adjustment"], B, 9, 12, TEAL, True, lines=2)
    p.para(
        M,
        354,
        "Vegetation and water baselines use earlier NDVI above 0.30 and MNDWI above zero, respectively. The other two terms use all usable pixels. Loss and built-up pixels can also count toward the flagged total.",
        B,
        9,
        12,
        lines=3,
    )
    p.heading(M, 398, "Reference validation")
    v = d["validation"]
    if v:
        p.text(
            R,
            402,
            "Latest submission   /   " + v["schema_name"],
            9,
            TEAL,
            True,
            right=True,
        )
    p.para(M, 423, d["validation_note"], B, 9.4, 13, lines=3)
    if v:
        for i, key in enumerate(("accuracy", "precision", "recall", "F1", "IoU")):
            x = M + i * (B / 5)
            p.tag(x, 467, key)
            p.text(x, 480, pct(v[key]), 11, INK, True)
        counts = "    /    ".join(f"{k} {v[k]:,}" for k in ("TN", "FP", "FN", "TP"))
        if "category_accuracy" in v:
            counts += "    /    Category agreement " + pct(v["category_accuracy"])
        p.text(M, 501, counts, 8.6, MUTED)
        p.text(
            M,
            516,
            "Reference "
            + v["reference_id"]
            + "   ·   Binary metrics include every flagged class. N/A indicates an undefined rate.",
            7.7,
            MUTED,
            limit=B,
        )
    else:
        p.box(
            M,
            462,
            B,
            61,
            "How to check accuracy",
            "Compare a representative sample of changed and stable locations with independent dated imagery or field records. Save those labels in Validation, then export the report again.",
        )
    p.line(M, 539, R)
    p.heading(M, 552, "Sources and detection settings")
    s = d["settings"]
    control = d["same_image"]
    rules = [
        (
            "Source",
            "Copernicus Sentinel-2 L2A via Earth Search. "
            + d["source"]
            + "  /  Detector "
            + d["detector"],
        ),
        ("Earlier scene", d["scenes"][0] + "  /  " + d["dates"][0] + " UTC"),
        ("Later scene", d["scenes"][1] + "  /  " + d["dates"][1] + " UTC"),
        (
            "Grid",
            f"Local Lambert azimuthal equal-area, {d['grid'][1]} × {d['grid'][0]} cells, {d['pixel_m2']:g} m² each. Bands "
            + ", ".join(d["bands"])
            + ".",
        ),
        (
            "Screening",
            d["coverage_text"]
            + " Excluded SCL codes "
            + ", ".join(map(str, d["excluded_scl"]))
            + ".",
        ),
        (
            "Detection",
            f"Change magnitude above {s['ndvi']:g} for NDVI or {s['mndwi']:g} for MNDWI. NDBI rise above {s['ndbi']:g}. RGB difference above {s['rgb']:g} with SSIM below {s['ssim']:g}. Minimum size {s['min_pixels']:,} pixels. Additional class rules apply.",
        ),
        (
            "Quality checks",
            (
                "Same-image control unavailable."
                if control is None
                else f"Same-image control flagged {control:,} pixels."
            )
            + " Check alignment at stable landmarks. Cloud edges, haze, seasonal differences and shadows can affect the result.",
        ),
    ]
    top = 583
    for (key, value), space in zip(rules, [24, 22, 22, 32, 35, 40, 39]):
        p.text(M, top, key, 8.7, TEAL, True)
        p.para(
            M + 95,
            top,
            value,
            B - 95,
            8.75,
            11.5,
            INK,
            lines=1 if space <= 24 else (2 if space <= 35 else 3),
        )
        top += space
    c.showPage()


def render(folder, d):
    for weight in ("Regular", "Bold"):
        font = "GeoText" if weight == "Regular" else "GeoBold"
        if font not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(
                TTFont(font, str(FONT_DIR / ("Inter-" + weight + ".ttf")))
            )
    out = io.BytesIO()
    c = canvas.Canvas(out, pagesize=A4, pageCompression=1)
    c.setTitle("GeoNex | Satellite change report | " + d["id"])
    c.setAuthor("GeoNex")
    c.setSubject("Sentinel-2 L2A observations from " + " to ".join(d["dates"]))
    overview(c, folder, d)
    hotspots(c, folder, d)
    methods(c, d)
    c.save()
    return out.getvalue()
