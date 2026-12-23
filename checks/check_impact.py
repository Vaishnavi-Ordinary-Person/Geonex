"""Offline checks for the Phase 8 formulas and map boundaries. No saved runs are modified."""

import sys
import unittest
from pathlib import Path

import numpy as np
from rasterio.crs import CRS
from rasterio.transform import from_origin
from shapely.geometry import box

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import impact_engine as engine


class ScoreChecks(unittest.TestCase):
    def test_formula_and_clamping(self):
        terms = [(5, 10, 20), (2, 4, 20), (1, 20, 20), (10, 20, 20)]
        score = engine.priority(terms)
        self.assertAlmostEqual(score["value"], 41.0)
        self.assertEqual(score["band"], "Moderate")
        self.assertFalse(score["renormalized"])
        self.assertEqual(engine.priority([(4, 2, 2)] * 4)["value"], 100.0)
        self.assertEqual(engine.priority([(0, 2, 2)] * 4)["value"], 0.0)

    def test_unavailable(self):
        terms = [(1, 2, 4), (0, 0, 4), (0, 4, 0), (1, 4, 4)]
        score = engine.priority(terms)
        self.assertAlmostEqual(score["value"], 100 * (35 * 0.5 + 20 * 0.25) / 55)
        self.assertTrue(score["renormalized"])
        for term in score["components"][1:3]:
            self.assertIsNone(term["fraction"])
            self.assertIsNone(term["points"])
        self.assertIsNone(engine.priority(terms, (0, 100, 0, 0))["value"])

    def test_invalid_weights(self):
        for weights in [(0, 0, 0, 0), (-1, 1, 100, 0), (100,), (0, 0, 0, np.nan)]:
            with self.assertRaises(ValueError):
                engine.priority([(0, 1, 1)] * 4, weights)

    def test_bands(self):
        self.assertEqual(
            [engine.band(n) for n in [None, 20, 40, 60, 80, 80.0001]],
            ["Unavailable", "Minimal", "Low", "Moderate", "High", "Critical"],
        )

    def test_excluded_pixels(self):
        grid = np.array([[3, 0], [1, 255]], dtype=np.uint8)
        layers = {k: np.ones((3, 2, 2)) for k in ["NDVI", "MNDWI", "NDBI"]}
        self.assertEqual(
            engine.measure(grid, layers), [(1, 3, 3), (1, 3, 3), (0, 3, 3), (2, 3, 3)]
        )


class GeometryChecks(unittest.TestCase):
    def test_holes_diagonals_and_classes(self):
        grid = np.array(
            [[1, 1, 1, 0], [1, 255, 1, 0], [1, 1, 1, 2], [0, 0, 2, 1]],
            dtype=np.uint8,
        )
        groups = engine.identify(grid)
        self.assertEqual(groups[0, 0], groups[3, 3])
        self.assertNotEqual(groups[3, 3], groups[2, 3])
        self.assertEqual(groups[1, 1], 0)
        geometries = engine.geometries(
            groups, CRS.from_epsg(3857), from_origin(0, 80, 20, 20), 0
        )
        self.assertEqual(len(geometries), 2)
        for g in geometries.values():
            self.assertTrue(g.is_valid)
            self.assertEqual(len(g.geoms), 2)
        self.assertEqual(
            sum(len(part.interiors) for part in geometries[groups[0, 0]].geoms), 1
        )

    def test_dateline(self):
        parts = engine.wgs84(box(179.9, 1, 180.1, 2))
        self.assertTrue(parts.is_valid)
        self.assertEqual(len(parts.geoms), 2)
        self.assertAlmostEqual(parts.area, 0.2)
        self.assertEqual(parts.bounds, (-180, 1, 180, 2))

    def test_empty_scene(self):
        groups = engine.identify(np.zeros((4, 4), dtype=np.uint8))
        self.assertEqual(
            engine.geometries(
                groups, CRS.from_epsg(3857), from_origin(0, 80, 20, 20), 0
            ),
            {},
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
