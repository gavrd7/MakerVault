"""Elegoo must use the same native bed-type picker as the Orca-family engines."""
import json
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from core.slicer_plate_types import inspect_engine_plates
from core.slicer_profiles import SlicerProfileError


class ElegooBedTypeSelectionTests(SimpleTestCase):
    @patch("core.slicer_plate_types.resolved_native_profile")
    def test_cc2_native_declaration_drives_available_bed_types(self, resolve):
        printer = SimpleNamespace(engine="elegooslicer", kind="printer",
                                  engine_version="1.5.3.5", provenance="")
        resolve.return_value = json.dumps({
            "support_multi_bed_types": "1",
            "default_bed_type": "Textured PEI Plate",
            "not_support_bed_types": ["Cool Plate"],
        }).encode()
        found = inspect_engine_plates(printer)
        self.assertEqual(found["default"], "textured_pei")
        self.assertIn("textured_pei", found["supported"])
        self.assertNotIn("cool", found["supported"])

    @patch("core.slicer_plate_types.resolved_native_profile")
    def test_unknown_plate_capabilities_do_not_invent_all_beds(self, resolve):
        printer = SimpleNamespace(engine="elegooslicer", kind="printer",
                                  engine_version="1.5.3.5", provenance="")
        resolve.return_value = json.dumps({"default_bed_type": "Textured PEI Plate"}).encode()
        self.assertEqual(inspect_engine_plates(printer)["supported"], ["textured_pei"])
        resolve.return_value = b'{}'
        self.assertEqual(inspect_engine_plates(printer)["supported"], [])

    @patch("core.slicer_plate_types.resolved_native_profile")
    def test_contradictory_native_default_is_rejected(self, resolve):
        printer = SimpleNamespace(engine="elegooslicer", kind="printer",
                                  engine_version="1.5.3.5", provenance="")
        resolve.return_value = json.dumps({
            "support_multi_bed_types": "1",
            "default_bed_type": "Textured PEI Plate",
            "not_support_bed_types": ["Textured PEI Plate"],
        }).encode()
        with self.assertRaises(SlicerProfileError):
            inspect_engine_plates(printer)
