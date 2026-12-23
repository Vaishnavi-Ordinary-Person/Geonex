"""Phase 7: review and score reference pixels on the original analysis grid."""

import base64
import binascii
import csv
import io
import re
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal
from uuid import uuid4

import numpy as np
from fastapi import Body, HTTPException
from fastapi.responses import FileResponse, Response
from PIL import Image, PngImagePlugin
from pydantic import BaseModel, ConfigDict, Field
import rasterio as rio

IGNORE = 255
Schema = Literal["binary", "categories"]


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    data: str = Field(max_length=1500000)
    schema_name: Schema = "binary"


class Evaluation(Selection):
    source: Literal["manual", "upload", "mixed"]
    independent: Literal[True]
    note: str = Field(default="", max_length=280)


def require(ok, message):
    if not ok:
        raise HTTPException(422, message)


def load_grid(folder):
    with rio.open(folder / "change_mask.tif") as src:
        return src.read(1)


def encode(array):
    return base64.b64encode(array.tobytes()).decode("ascii")


def decode(selection, grid):
    try:
        raw = base64.b64decode(selection.data, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise HTTPException(422, "The label data could not be decoded.") from exc
    require(len(raw) == grid.size, "Use the full analysis grid for this run.")
    return np.frombuffer(raw, dtype=np.uint8).reshape(grid.shape)


def read_png(body, shape, run_id, schema):
    try:
        with Image.open(io.BytesIO(body), formats=["PNG"]) as im:
            require(
                im.mode == "L"
                and getattr(im, "n_frames", 1) == 1
                and "transparency" not in im.info,
                "Use one 8-bit grayscale PNG without transparency.",
            )
            require(
                im.size == shape[::-1],
                f"Expected a {shape[1]} × {shape[0]} PNG on the original grid. Do not resize a screenshot.",
            )
            require(
                im.info.get("GeoNexRun", run_id) == run_id,
                "This reference was exported for another run. Check the run and grid.",
            )
            require(
                im.info.get("GeoNexSchema", schema) == schema,
                "Choose the matching binary or category format for this PNG.",
            )
            require(
                im.info.get("exif") is None or im.getexif().get(274, 1) == 1,
                "Use a PNG without rotation or reflection.",
            )
            return np.array(im)
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as exc:
        raise HTTPException(
            422, "Could not read the PNG. Use an 8-bit grayscale image."
        ) from exc


def png(labels, run_id, schema):
    buffer = io.BytesIO()
    meta = PngImagePlugin.PngInfo()
    meta.add_text("GeoNexRun", run_id)
    meta.add_text("GeoNexSchema", schema)
    Image.fromarray(labels).save(buffer, format="PNG", pnginfo=meta)
    return buffer.getvalue()


def screen(grid, labels, schema, classes):
    require(
        labels.shape == grid.shape and labels.dtype == np.uint8,
        "The reference must match this run's grid.",
    )
    ceiling = 1 if schema == "binary" else len(classes) - 1
    allowed = "0, 1 and 255" if ceiling == 1 else f"0 through {ceiling} and 255"
    require(
        not ((labels > ceiling) & (labels != IGNORE)).any(),
        f"Use only {allowed} in this mask.",
    )
    excluded = int(((labels != IGNORE) & (grid == IGNORE)).sum())
    valid_labels = np.where(grid == IGNORE, np.uint8(IGNORE), labels)
    require(
        (valid_labels != IGNORE).any(),
        "No labeled pixels inside the valid area. Choose a usable pixel on either image.",
    )
    return valid_labels, excluded


def ratio(a, b):
    return a / b if b else None


def scores(tn, fp, fn, tp):
    return dict(
        TN=tn,
        FP=fp,
        FN=fn,
        TP=tp,
        accuracy=ratio(tn + tp, tn + fp + fn + tp),
        precision=ratio(tp, tp + fp),
        recall=ratio(tp, tp + fn),
        F1=ratio(2 * tp, 2 * tp + fp + fn),
        IoU=ratio(tp, tp + fp + fn),
    )


def evaluate(grid, labels, schema, classes):
    # Rows are reference, columns are predictions. Ignored cells never count as stable.
    used = (labels != IGNORE) & (grid != IGNORE)
    n = int(used.sum())
    require(n > 0, "Add reference labels to valid pixels before scoring.")
    pred = grid[used].astype(np.int64)
    truth = labels[used].astype(np.int64)
    counts = np.bincount(2 * (truth > 0) + (pred > 0), minlength=4).tolist()
    out = scores(*counts)
    valid = int((grid != IGNORE).sum())
    out.update(
        samples=n,
        valid_pixels=valid,
        coverage=n / valid,
        reference_changed=int((truth > 0).sum()),
        reference_stable=int((truth == 0).sum()),
        unlabeled=valid - n,
        excluded=int(grid.size - valid),
        representative="Unverified",
        schema_name=schema,
    )
    if schema == "categories":
        size = len(classes)
        matrix = np.bincount(truth * size + pred, minlength=size * size).reshape(
            size, size
        )
        per_class = []
        for i, c in enumerate(classes):
            tp = int(matrix[i, i])
            fn = int(matrix[i].sum()) - tp
            fp = int(matrix[:, i].sum()) - tp
            per_class.append(
                dict(
                    code=i,
                    category=c["category"],
                    support=tp + fn,
                    **scores(n - tp - fp - fn, fp, fn, tp),
                )
            )
        out.update(
            matrix=matrix.tolist(),
            categories=per_class,
            category_accuracy=int(matrix.trace()) / n,
        )
    return out


def install(app, result_folder, read, write, lock, history):
    def get(key):
        folder = result_folder(key)
        return folder, read(folder / "stats.json"), load_grid(folder)

    def save(folder, stats, grid, raw, schema, source, declaration=False, comment=""):
        categories = stats["categories"]
        labels, dropped = screen(grid, raw, schema, categories)
        metrics = evaluate(grid, labels, schema, categories)
        vid = uuid4().hex
        p = stats["phase3"]
        metrics.update(
            reference_id=vid,
            run_id=folder.name,
            created=datetime.now(timezone.utc).isoformat(),
            source=source,
            independence_declared=declaration,
            review_note=comment.strip(),
            dropped=dropped,
            scenes=[p[name]["id"] for name in ("before", "after")],
            grid_shape=list(grid.shape),
            settings=stats["settings"],
            note="Scores describe these labels only. Independence and representativeness cannot be verified automatically.",
        )
        with lock:
            root = folder / "references"
            root.mkdir(exist_ok=True)
            with TemporaryDirectory(dir=root) as stage:
                dest = Path(stage) / "complete"
                dest.mkdir()
                (dest / "reference.png").write_bytes(png(labels, folder.name, schema))
                write(dest / "metrics.json", metrics)
                dest.rename(root / vid)
            write(folder / "validation.json", metrics)
        return metrics

    @app.get("/api/review")
    def available():
        """Find pairs without sending the detection summaries to the reviewer."""
        return [
            {
                "id": r["id"],
                "before": r["before"],
                "after": r["after"],
                "center": r["center"],
                "roi": r["roi"],
            }
            for r in history()
        ]

    @app.get("/api/results/{key}/review")
    def review(key: str):
        """Original analysis grid and usable pixels only. No predictions."""
        folder, stats, grid = get(key)
        p = stats["phase3"]
        return dict(
            id=folder.name,
            before=p["before"]["datetime"],
            after=p["after"]["datetime"],
            center=p["center"],
            roi=p.get("roi"),
            width=grid.shape[1],
            height=grid.shape[0],
            valid=encode((grid != IGNORE).astype(np.uint8)),
            valid_count=int((grid != IGNORE).sum()),
            pixel_m2=stats["pixel_m2"],
            transform=p["transform"],
            crs_wkt=p["crs_wkt"],
            classes=[c["category"] for c in stats["categories"]],
        )

    @app.post("/api/results/{key}/review/import")
    def preview(
        key: str,
        schema_name: Schema = "binary",
        reference: bytes = Body(..., media_type="image/png"),
    ):
        """Read and screen a reference PNG without scoring or saving it."""
        folder, stats, grid = get(key)
        raw = read_png(reference, grid.shape, folder.name, schema_name)
        labels, dropped = screen(grid, raw, schema_name, stats["categories"])
        return dict(data=encode(labels), dropped=dropped)

    @app.post("/api/results/{key}/review/png")
    def draft(key: str, selection: Selection):
        folder, stats, grid = get(key)
        labels, _ = screen(
            grid, decode(selection, grid), selection.schema_name, stats["categories"]
        )
        return Response(
            png(labels, folder.name, selection.schema_name), media_type="image/png"
        )

    @app.post("/api/results/{key}/review/score")
    def score(key: str, submission: Evaluation):
        """Save one independent reference set. Previous evaluations remain available."""
        folder, stats, grid = get(key)
        return save(
            folder,
            stats,
            grid,
            decode(submission, grid),
            submission.schema_name,
            submission.source,
            submission.independent,
            submission.note,
        )

    @app.post("/api/results/{key}/validate")
    def validate(key: str, reference: bytes = Body(..., media_type="image/png")):
        """Phase 5 binary PNG API. Caller is responsible for independent labels."""
        folder, stats, grid = get(key)
        return save(
            folder,
            stats,
            grid,
            read_png(reference, grid.shape, folder.name, "binary"),
            "binary",
            "api",
        )

    def record(key, vid):
        folder = result_folder(key)
        path = folder / "references" / vid
        if (
            not re.fullmatch(r"[0-9a-f]{32}", vid)
            or path.is_symlink()
            or not (path / "metrics.json").is_file()
        ):
            raise HTTPException(404, "Unknown validation record.")
        return path

    @app.get("/api/results/{key}/reviews")
    def reviews(key: str):
        root = result_folder(key) / "references"
        files = [
            f
            for f in root.glob("*/metrics.json")
            if re.fullmatch(r"[0-9a-f]{32}", f.parent.name)
            and not f.parent.is_symlink()
        ]
        return [
            read(f)
            for f in sorted(files, key=lambda f: f.stat().st_mtime_ns, reverse=True)
        ]

    @app.get("/api/results/{key}/reviews/{vid}/{kind}")
    def download(key: str, vid: str, kind: Literal["png", "json", "csv"]):
        path = record(key, vid)
        name = path.parent.parent.name + "_" + vid[:8]
        if kind in ("png", "json"):
            file = path / ("reference.png" if kind == "png" else "metrics.json")
            return FileResponse(file, filename=name + "_" + file.name)
        with Image.open(path / "reference.png") as im:
            labels = np.asarray(im)
        grid = load_grid(path.parent.parent)
        rows, cols = np.nonzero((labels != IGNORE) & (grid != IGNORE))
        buf = io.StringIO()
        table = csv.writer(buf)
        table.writerow(
            [
                "run_id",
                "reference_id",
                "row_0_based",
                "column_0_based",
                "reference_label",
            ]
        )
        table.writerows(
            (path.parent.parent.name, vid, int(r), int(c), int(labels[r, c]))
            for r, c in zip(rows, cols)
        )
        return Response(
            buf.getvalue(),
            media_type="text/csv",
            headers={
                "Content-Disposition": f'attachment; filename="{name}_labels.csv"'
            },
        )
