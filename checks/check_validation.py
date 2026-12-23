import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from reference_validation import evaluate, screen, read_png, png
from fastapi import HTTPException
import numpy as np

classes = [dict(category=str(i)) for i in range(8)]


def arr(x):
    return np.array([x], dtype="uint8")


def calculate(pred, ref, scheme="binary"):
    g = arr(pred)
    lab, n = screen(g, arr(ref), scheme, classes)
    return evaluate(g, lab, scheme, classes), n


s, n = calculate([0, 0, 3, 1, 2, 0, 7, 255, 1], [0, 0, 0, 1, 1, 1, 1, 1, 255])
assert n == 1 and s["samples"] == 7 and s["coverage"] == 7 / 8 and s["excluded"] == 1
assert [s[k] for k in ("TN", "FP", "FN", "TP")] == [2, 1, 1, 3]
assert [s[k] for k in ("accuracy", "precision", "recall", "F1", "IoU")] == [
    5 / 7,
    0.75,
    0.75,
    0.75,
    0.6,
]
m, n = calculate([0, 0, 2, 255], [0, 0, 255, 0])
assert m["accuracy"] == 1 and all(
    m[k] is None for k in ["precision", "recall", "F1", "IoU"]
)
t, _ = calculate([1, 2, 1, 0, 4, 4, 255], [1, 2, 0, 3, 4, 2, 1], "categories")
assert t["category_accuracy"] == 3 / 6 and t["samples"] == 6 and t["accuracy"] == 4 / 6
assert t["categories"][2]["precision"] == 1 and t["categories"][2]["recall"] == 0.5
assert t["categories"][2]["F1"] == 2 / 3 and t["categories"][2]["IoU"] == 0.5
assert t["matrix"][2][4] == 1 and t["matrix"][0][1] == 1 and t["matrix"][3][0] == 1


def invalid(fn):
    try:
        fn()
    except HTTPException as e:
        assert e.status_code == 422
        return
    raise AssertionError("Error expected")


invalid(lambda: calculate([0, 1], [2, 1]))
invalid(lambda: calculate([0, 1], [255, 255]))
invalid(lambda: calculate([255, 0], [0, 255]))
invalid(lambda: calculate([1, 2], [8, 0], "categories"))
p = png(arr([0, 1, 255]), "same", "binary")
assert (read_png(p, (1, 3), "same", "binary") == arr([0, 1, 255])).all()
invalid(lambda: read_png(p, (1, 3), "other", "binary"))
invalid(lambda: read_png(p, (1, 3), "same", "categories"))
invalid(lambda: read_png(p, (3, 1), "same", "binary"))
print(
    "PASS hand-counted scores, missing classes, nodata exclusion, category matrix, PNG grid and mismatched imports"
)
