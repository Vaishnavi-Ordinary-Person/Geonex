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

