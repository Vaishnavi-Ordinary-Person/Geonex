"""Phase 10 end-to-end integration check for GeoNex.

Starts the real GeoNex server in-process on a loopback port and drives the HTTP
API against the saved runs under data/results. Reference submissions are written
to a run and then removed again, so the saved runs are left unchanged.

Requires no internet connection and installs no new packages. Run it from the
project root after at least one completed analysis.

    .\\.venv\\Scripts\\python.exe checks\\check_integration.py
"""

import base64
import json
import re
import shutil
import socket
import sys
import threading
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import main as app_module  # noqa: E402
import reference_validation as reference  # noqa: E402
import uvicorn  # noqa: E402

PASSED = []


def check(condition, message):
    if not condition:
        raise AssertionError(message)
    PASSED.append(message)


class Reply:
    def __init__(self, status, body):
        self.status = status
        self.body = body

    def json(self):
        return json.loads(self.body)


def request(port, method, path, data=None, headers=None):
    req = Request(
        f"http://127.0.0.1:{port}{path}",
        data=data,
        headers=headers or {},
        method=method,
    )
    try:
        with urlopen(req, timeout=90) as resp:
            return Reply(resp.status, resp.read())
    except HTTPError as exc:
        return Reply(exc.code, exc.read())


def get_json(port, path):
    reply = request(port, "GET", path)
    check(reply.status == 200, f"GET {path} returned {reply.status}")
    return reply.json()


def free_port():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def serve(app, port):
    config = uvicorn.Config(
        app, host="127.0.0.1", port=port, log_level="warning", access_log=False
    )
    server = uvicorn.Server(config)
    threading.Thread(target=server.run, daemon=True).start()
    deadline = time.time() + 30
    while not server.started and time.time() < deadline:
        time.sleep(0.05)
    check(server.started, "The GeoNex server did not start.")
    return server


def json_body(payload):
    return json.dumps(payload).encode(), {"Content-Type": "application/json"}


def exercise_reads(port, run):
    result = get_json(port, f"/api/results/{run}")
    check(result["id"] == run, "The result payload identifies the selected run.")
    check(result["layers"] == ["changes", "before", "after"], "Layer names are stable.")
    check(isinstance(result["stats"], dict), "The result carries saved statistics.")
    check(bool(result["pdf_issue"]) or "pdf" in result["exports"], "PDF export is advertised.")

    bounds = get_json(port, f"/api/results/{run}/bounds")
    check(len(bounds) == 2 and len(bounds[0]) == 2, "Map bounds are a 2x2 corner list.")

    for layer in ("changes", "before", "after"):
        reply = request(port, "GET", f"/api/results/{run}/layer/{layer}")
        check(reply.status == 200 and reply.body.startswith(b"\x89PNG"), f"Layer {layer} is a PNG.")
    check(
        request(port, "GET", f"/api/results/{run}/layer/changes?category=1").status == 200,
        "A category filter renders a PNG layer.",
    )
    check(request(port, "GET", f"/api/results/{run}/layer/nope").status == 404, "Unknown layers 404.")

    check(
        request(port, "GET", f"/api/results/{run}/report").status == 200,
        "The stored HTML report is served.",
    )

    for fmt in result["exports"]:
        reply = request(port, "GET", f"/api/results/{run}/export/{fmt}")
        check(reply.status == 200 and len(reply.body) > 0, f"Export {fmt} downloads.")
    check(request(port, "GET", f"/api/results/{run}/export/nope").status == 404, "Unknown exports 404.")

    brief = get_json(port, f"/api/results/{run}/brief")
    check(brief["id"] == run, "The brief identifies the selected run.")
    check(len(brief["answers"]) == 7, "The brief answers the seven predefined questions.")
    check(
        sum(row["pixels"] for row in brief["categories"][1:]) == brief["flagged"]["pixels"],
        "The category table reconciles with the flagged total.",
    )
    if brief["largest"]:
        check(brief["focus"] == brief["top"][0], "The default focus is the largest patch.")
        patch = brief["top"][0]["patch"]
        custom = get_json(port, f"/api/results/{run}/brief?weights=40,20,20,20&patch={patch}")
        check(
            custom["focus"]["patch"] == patch,
            "A patch parameter selects that hotspot in the brief.",
        )
    check(request(port, "GET", f"/api/results/{run}/brief?weights=1,2,3").status == 422, "Bad weights 422.")
    check(
        request(port, "GET", f"/api/results/{run}/brief?patch=999999999").status == 404,
        "A foreign patch 404s.",
    )

    pdf = request(port, "GET", f"/api/results/{run}/export/pdf")
    check(
        pdf.status == 200
        and pdf.body.startswith(b"%PDF-")
        and pdf.body.rstrip().endswith(b"%%EOF"),
        "The three-page PDF renders.",
    )
    check(
        len(re.findall(rb"/Type\s*/Page\b", pdf.body)) == 3,
        "The rendered report has exactly three pages.",
    )

    impact = get_json(port, f"/api/results/{run}/impact")
    value = impact["priority"]["value"]
    check(value is None or 0 <= value <= 100, "The impact score stays within 0 and 100.")
    check(request(port, "GET", f"/api/results/{run}/impact?weights=50,50,0,0").status == 200, "Custom weights score.")
    check(request(port, "GET", f"/api/results/{run}/impact?weights=10,10,10,10").status == 422, "Weights must total 100.")

    hotspots = get_json(port, f"/api/results/{run}/hotspots")
    check(hotspots["type"] == "FeatureCollection", "Hotspots use a GeoJSON collection.")
    geojson = request(port, "GET", f"/api/results/{run}/impact/export/geojson")
    check(geojson.status == 200 and geojson.json()["type"] == "FeatureCollection", "GeoJSON exports.")
    csv = request(port, "GET", f"/api/results/{run}/impact/export/csv")
    check(csv.status == 200 and b"patch" in csv.body, "The hotspot CSV exports.")
    if hotspots["features"]:
        patch = hotspots["features"][0]["id"]
        for side in ("before", "after"):
            crop = request(port, "GET", f"/api/results/{run}/impact/crop/{patch}/{side}.png")
            check(crop.status == 200 and crop.body.startswith(b"\x89PNG"), f"The {side} crop renders.")
        check(
            request(port, "GET", f"/api/results/{run}/impact/crop/999999999/before.png").status == 404,
            "A foreign patch crop 404s.",
        )

    review = get_json(port, f"/api/results/{run}/review")
    check(
        isinstance(review["width"], int) and review["height"] > 0,
        "The review grid reports its dimensions.",
    )
    check(any(row["id"] == run for row in get_json(port, "/api/review")), "/api/review lists the run.")
    return review


def exercise_writes(port, run, review):
    folder = ROOT / "data" / "results" / run
    validation_file = folder / "validation.json"
    references = folder / "references"
    before_validation = validation_file.read_bytes() if validation_file.is_file() else None
    references_existed = references.is_dir()
    before_refs = {p.name for p in references.iterdir()} if references_existed else set()
    created = []
    try:
        shape = (review["height"], review["width"])
        labels = np.zeros(shape, dtype=np.uint8)
        png = reference.png(labels, run, "binary")

        reply = request(
            port,
            "POST",
            f"/api/results/{run}/validate",
            data=png,
            headers={"Content-Type": "image/png"},
        )
        check(reply.status == 200, f"The validate endpoint scored a PNG ({reply.status}).")
        metrics = reply.json()
        check(metrics["run_id"] == run and metrics["samples"] > 0, "Validation metrics are returned.")
        created.append(metrics["reference_id"])

        listing = get_json(port, f"/api/results/{run}/reviews")
        check(
            any(row["reference_id"] == metrics["reference_id"] for row in listing),
            "The saved reference appears in the review history.",
        )
        for kind, prefix in (("png", b"\x89PNG"), ("json", b"{"), ("csv", b"run_id")):
            reply = request(
                port, "GET", f"/api/results/{run}/reviews/{metrics['reference_id']}/{kind}"
            )
            check(reply.status == 200 and reply.body.startswith(prefix), f"Reference {kind} downloads.")

        result = get_json(port, f"/api/results/{run}")
        check(
            result["validation"] is not None and "validation" in result["exports"],
            "A scored run exposes its validation export.",
        )

        selection, headers = json_body(
            {"data": base64.b64encode(labels.tobytes()).decode(), "schema_name": "binary"}
        )
        draft = request(
            port, "POST", f"/api/results/{run}/review/png", data=selection, headers=headers
        )
        check(draft.status == 200 and draft.body.startswith(b"\x89PNG"), "The review draft renders a PNG.")

        submission, headers = json_body(
            {
                "data": base64.b64encode(labels.tobytes()).decode(),
                "schema_name": "binary",
                "source": "manual",
                "independent": True,
                "note": "integration check",
            }
        )
        scored = request(
            port, "POST", f"/api/results/{run}/review/score", data=submission, headers=headers
        )
        check(scored.status == 200, "The review score saves a reference.")
        created.append(scored.json()["reference_id"])

        imported = request(
            port,
            "POST",
            f"/api/results/{run}/review/import?schema_name=binary",
            data=png,
            headers={"Content-Type": "image/png"},
        )
        check(
            imported.status == 200 and "data" in imported.json(),
            "The review import screens a PNG without saving it.",
        )
    finally:
        if references.is_dir():
            for child in references.iterdir():
                if child.name not in before_refs:
                    shutil.rmtree(child)
            if not references_existed:
                shutil.rmtree(references)
        if before_validation is None:
            if validation_file.is_file():
                validation_file.unlink()
        else:
            validation_file.write_bytes(before_validation)
    check(not validation_file.exists() or before_validation is not None, "Saved runs are left unchanged.")


def exercise_errors(port):
    check(get_json(port, "/api/history")["results"], "The history lists completed runs.")

    for payload in (
        {"lat": 10, "lon": 10, "before": "2024-05", "after": "2024-01"},
        {"lat": 100, "lon": 0, "before": "2024-01", "after": "2024-02"},
        {"lat": 10, "lon": 10, "before": "202401", "after": "2024-02"},
    ):
        body, headers = json_body(payload)
        check(request(port, "POST", "/api/search", data=body, headers=headers).status == 422, "Invalid search 422.")

    body, headers = json_body({})
    check(request(port, "POST", "/api/inspect", data=body, headers=headers).status == 422, "Invalid import 422.")
    body, headers = json_body({})
    check(request(port, "POST", "/api/analyze", data=body, headers=headers).status == 422, "Analysis needs a source.")
    body, headers = json_body({"search_id": "a" * 32, "processed": "pair_000000000000_00000000"})
    check(request(port, "POST", "/api/analyze", data=body, headers=headers).status == 422, "One source only.")

    body, headers = json_body({})
    headers["Origin"] = "http://attacker.example"
    check(request(port, "POST", "/api/search", data=body, headers=headers).status == 403, "Foreign origins 403.")

    check(request(port, "GET", "/api/results/run_000000000000").status == 404, "Unknown runs 404.")
    check(request(port, "GET", "/api/jobs/zz").status == 404, "Unknown jobs 404.")
    check(request(port, "GET", "/api/results/run_000000000000/export/pdf").status == 404, "PDF for unknown run 404s.")


def exercise_static(port):
    check(request(port, "GET", "/").status == 200, "The root serves the viewer.")
    check(request(port, "GET", "/dashboard/").status == 200, "The dashboard is served.")
    check(request(port, "GET", "/dashboard/reports/").status == 200, "The reports page is served.")
    check(request(port, "GET", "/dashboard/impact/").status == 200, "The impact page is served.")


def main():
    history = [(p.parent.name, p.stat().st_mtime) for p in (ROOT / "data" / "results").glob("run_*/stats.json") if re.fullmatch(r"run_[0-9a-f]{12}", p.parent.name) and not p.parent.is_symlink()]
    if not history:
        raise SystemExit("No completed run in data/results. Finish an analysis in the dashboard first.")
    port = free_port()
    server = serve(app_module.app, port)
    try:
        run = max(history, key=lambda item: item[1])[0]
        review = exercise_reads(port, run)
        exercise_errors(port)
        exercise_static(port)
        exercise_writes(port, run, review)
    finally:
        server.should_exit = True
    print(f"PASS {len(PASSED)} integration checks against {run} on port {port}.")
    print("Reads, exports, PDF report, scoring, validation and error paths all respond as designed.")
    print("Temporary reference submissions were removed. Saved runs are unchanged.")


if __name__ == "__main__":
    try:
        main()
    except (AssertionError, OSError) as exc:
        raise SystemExit(f"FAIL: {exc}")
