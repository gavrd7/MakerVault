"""Anycubic native Kobra X UI geometry must be native and read-only."""
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from core.slicer_bed import inspect_orca_plate
from core.slicer_profiles import SlicerProfileError


class AnycubicNativeBedTests(SimpleTestCase):
    def test_kobra_x_native_polygon_and_height(self):
        profile = SimpleNamespace(engine="anycubicslicernext", kind="printer")
        native = {
            "name": "Anycubic Kobra X 0.4 nozzle",
            "printable_area": ["0x0", "260x0", "260x260", "0x260"],
            "printable_height": "260",
        }
        with patch("core.slicer_bed._inspect_source", return_value=native):
            result = inspect_orca_plate(profile)
        self.assertEqual(result["status"], "available")
        self.assertEqual(result["size_mm"], [260, 260, 260])
        self.assertEqual(result["fit_check"], "not_performed")

    def test_non_native_profile_is_rejected(self):
        with self.assertRaises(SlicerProfileError):
            inspect_orca_plate(SimpleNamespace(engine="cura", kind="printer"))
