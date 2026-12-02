"""Kobra X native profile identity checks never manufacture machine commands."""
import json
from django.test import SimpleTestCase

from core.slicer_anycubic_machine_profile import (
    inspect_kobra_x_profile, AnycubicMachineProfileError,
)


class KobraXNativeMachineProfileTests(SimpleTestCase):
    def test_preserves_native_machine_scripts_by_digest(self):
        raw = json.dumps({
            "type": "machine", "name": "Anycubic Kobra X 0.4 nozzle",
            "nozzle_diameter": ["0.4"],
            "single_extruder_multi_material": "1",
            "machine_start_gcode": "G28\nM117 READY",
            "machine_end_gcode": "M104 S0",
        }).encode()
        report = inspect_kobra_x_profile(raw, require_machine_scripts=True)
        self.assertEqual(report["profile_name"], "Anycubic Kobra X 0.4 nozzle")
        self.assertFalse(report["printer_submission_verified"])
        self.assertFalse(report["physical_feeder_mapping_verified"])
        self.assertIn("machine_start_gcode", report["machine_script_sha256"])
        self.assertEqual(report["slicer_topology"]["slicer_topology"],
                         "single_nozzle_material_changer")

    def test_other_anycubic_machine_not_accepted_as_kobra_x(self):
        for name in ("Anycubic Kobra 3 0.4 nozzle", "Anycubic Kobra S1 0.4 nozzle"):
            with self.assertRaises(AnycubicMachineProfileError):
                inspect_kobra_x_profile(json.dumps({
                    "name": name, "nozzle_diameter": ["0.4"],
                }))

    def test_missing_native_machine_scripts_blocks_submission_preflight(self):
        raw = json.dumps({"name": "Kobra X", "nozzle_diameter": ["0.4"]})
        self.assertFalse(inspect_kobra_x_profile(raw)["printer_submission_verified"])
        with self.assertRaisesRegex(AnycubicMachineProfileError, "incomplete"):
            inspect_kobra_x_profile(raw, require_machine_scripts=True)
