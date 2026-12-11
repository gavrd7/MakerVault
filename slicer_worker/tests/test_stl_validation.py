import math
import struct
from unittest import TestCase
from unittest.mock import patch

from slicer_worker.stl_validation import (StlCapacityError, StlValidationError,
                                          stl_triangle_budget, validate_stl)


def binary_triangle(values=None):
    values = values or (0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 10.0, 0.0, 0.0, 0.0, 10.0, 0.0)
    return b"Binary STL".ljust(80, b" ") + struct.pack("<I", 1) + struct.pack("<12fH", *values, 0)


ASCII_TRIANGLE = b"""solid part
facet normal 0 0 1
 outer loop
  vertex 0 0 0
  vertex 10 0 0
  vertex 0 10 0
 endloop
endfacet
endsolid part
"""


class StlValidationTests(TestCase):
    def test_valid_binary_and_ascii_stl(self):
        self.assertEqual(validate_stl(binary_triangle())["triangles"], 1)
        self.assertEqual(validate_stl(binary_triangle())["format"], "binary")
        self.assertEqual(validate_stl(ASCII_TRIANGLE)["format"], "ascii")

    def test_cura_can_keep_a_stricter_coordinate_limit_for_either_format(self):
        far = (0, 0, 1, 0, 0, 0, 1001, 0, 0, 0, 10, 0)
        for raw in (binary_triangle(far), ASCII_TRIANGLE.replace(b"vertex 10 0 0", b"vertex 1001 0 0")):
            with self.subTest(raw=raw[:12]):
                self.assertEqual(validate_stl(raw)["triangles"], 1)
                with self.assertRaisesRegex(StlValidationError, "extreme coordinates"):
                    validate_stl(raw, max_triangles=100_000, max_coordinate_mm=1000)

    def test_incomplete_binary_and_invalid_mesh_are_rejected(self):
        for raw in (
            b"", b"stl", binary_triangle()[:-1], b"not-a-mesh",
            binary_triangle((0, 0, math.inf, 0, 0, 0, 1, 0, 0, 0, 1, 0)),
            ASCII_TRIANGLE.replace(b"vertex 0 10 0", b"vertex inf 0 0"),
        ):
            with self.subTest(raw=raw[:25]), self.assertRaises(StlValidationError):
                validate_stl(raw)

    def test_ascii_stl_rejects_misordered_and_unclosed_facets(self):
        for raw in (
            ASCII_TRIANGLE.replace(b"outer loop", b"endloop", 1),
            ASCII_TRIANGLE.replace(b"endfacet", b""),
            ASCII_TRIANGLE.replace(b"endsolid part", b""),
            ASCII_TRIANGLE.replace(b"vertex 0 10 0", b""),
            ASCII_TRIANGLE.replace(b"facet normal 0 0 1", b"facet normal inf 0 1"),
            ASCII_TRIANGLE + b"facet normal 0 0 1\\n",
            b"solid empty\\nendsolid empty\\n",
        ):
            with self.subTest(raw=raw[:80]), self.assertRaises(StlValidationError):
                validate_stl(raw)

    def test_committed_small_tetrahedron_fixture(self):
        from pathlib import Path
        fixture_path = Path(__file__).parents[1] / "fixtures" / "tetrahedron.stl"
        report = validate_stl(fixture_path.read_bytes())
        self.assertEqual(report, {"format": "ascii", "triangles": 4})

    def test_triangle_count_cap(self):
        data = b"header".ljust(80, b" ") + struct.pack("<I", 500_001)
        with self.assertRaises(StlValidationError):
            validate_stl(data)

    def test_dense_stl_with_confirmed_staging_triangle_count_and_size(self):
        from slicer_worker.probe import fixture_dense_stl

        data = fixture_dense_stl()
        self.assertEqual(len(data), 33_577_284)
        with patch("slicer_worker.resource_budget.memory_headroom", return_value=1024**3):
            self.assertEqual(validate_stl(data), {"format": "binary", "triangles": 671_544})
            with self.assertRaisesRegex(StlCapacityError, "triangle count exceeds"):
                validate_stl(data, max_triangles=500_000)
        with patch("slicer_worker.resource_budget.memory_headroom", return_value=512*1024**2):
            with self.assertRaisesRegex(StlCapacityError, "available input memory"):
                validate_stl(data)
        with patch("slicer_worker.stl_validation.model_input_budget", return_value=len(data)), \
                patch("slicer_worker.stl_validation.operation_memory_budget", return_value=None):
            with self.assertRaisesRegex(StlCapacityError, "triangle count exceeds"):
                validate_stl(data)

    def test_geometry_ceiling_and_live_memory_are_independent(self):
        with patch("slicer_worker.stl_validation.operation_memory_budget", return_value=8_000_000):
            self.assertEqual(stl_triangle_budget(), 5_000_000)
            self.assertEqual(stl_triangle_budget(max_triangles=1_500_000), 1_500_000)
            with self.assertRaisesRegex(StlValidationError, "Invalid bounded STL triangle budget"):
                stl_triangle_budget(max_triangles=5_000_001)
        with patch("slicer_worker.stl_validation.operation_memory_budget", return_value=600_000):
            self.assertEqual(stl_triangle_budget(), 600_000)
        with patch("slicer_worker.stl_validation.operation_memory_budget", return_value=None):
            self.assertEqual(stl_triangle_budget(), 500_000)
