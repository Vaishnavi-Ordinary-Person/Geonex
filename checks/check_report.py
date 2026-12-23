"""Check one saved GeoNex result and render a PDF in memory. Requires no network."""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
import environment_report as reports
from fastapi import HTTPException


def main():
    base = ROOT / "data" / "results"
    runs = [
        f.parent
        for f in base.glob("run_*/stats.json")
        if re.fullmatch("run_[a-f0-9]{12}", f.parent.name) and not f.parent.is_symlink()
    ]
    if len(sys.argv) > 1:
        runs = [p for p in runs if p.name == sys.argv[1]]
    if not runs:
        raise SystemExit(
            "No matching completed run. Finish an analysis in the dashboard first."
        )
    folder = max(runs, key=lambda p: (p / "stats.json").stat().st_mtime)
    data = reports.make_brief(folder)
    if data["pdf_issue"]:
        raise SystemExit(data["pdf_issue"])
    assert data["id"] == folder.name
    assert (
        sum(row["pixels"] for row in data["categories"][1:])
        == data["flagged"]["pixels"]
    )
    assert bool(data["largest"]) == bool(data["flagged"]["pixels"])
    if data["largest"]:
        assert data["focus"] == data["top"][0]
    if data["priority"]["value"] is not None:
        assert 0 <= data["priority"]["value"] <= 100
    pdf = reports.render(folder, data)
    assert pdf.startswith(b"%PDF-") and pdf.rstrip().endswith(b"%%EOF")
    assert len(re.findall(rb"/Type\s*/Page\b", pdf)) == 3
    print("Verified", folder.name, "with", data["patches"], "patches.")
    print(data["summary"])
    print(data["validation_note"])
    print("Three-page PDF generated in memory. Saved data is unchanged.")


if __name__ == "__main__":
    try:
        main()
    except HTTPException as exc:
        raise SystemExit(str(exc.detail))
