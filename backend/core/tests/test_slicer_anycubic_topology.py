"""Safety regression tests for Anycubic Next virtual and physical material separation."""
import unittest

from core.slicer_anycubic_topology import (
    AnycubicTopologyError, inspect_native_topology, validate_virtual_materials, known_ace_family,
)


class AnycubicTopologyTests(unittest.TestCase):
    def test_single_nozzle_mmu_does_not_infer_ace_slots(self):
        result = inspect_native_topology(
            '{"nozzle_diameter":["0.4"],"single_extruder_multi_material":"1"}'
        )
        self.assertEqual(result["slicer_topology"], "single_nozzle_material_changer")
        self.assertIsNone(result["ace_feeder_slots"])
        self.assertFalse(result["physical_material_mapping_verified"])
        self.assertFalse(result["printer_submission_verified"])

    def test_four_nozzle_settings_do_not_establish_four_feeders(self):
        result = inspect_native_topology({"nozzle_diameter": ["0.4"] * 4})
        self.assertEqual(result["native_extruder_settings"], 4)
        self.assertFalse(result["physical_nozzle_count_verified"])
        self.assertIsNone(result["ace_feeder_slots"])

    def test_reject_invalid_nozzles_and_unknown_flags(self):
        for machine in ({}, {"nozzle_diameter": [0]},
                        {"nozzle_diameter": [float("nan")]},
                        {"nozzle_diameter": [True]},
                        {"nozzle_diameter": [0.4], "single_extruder_multi_material": "maybe"}):
            with self.subTest(machine=machine), self.assertRaises(AnycubicTopologyError):
                inspect_native_topology(machine)

    def test_palette_is_virtual_not_physical(self):
        data = validate_virtual_materials(
            [{"filament_id": "PLA-Grey"}, {"filament_id": "PLA-Yellow"}]
        )
        self.assertEqual(data, [
            {"virtual_tool": 0, "filament_id": "PLA-Grey"},
            {"virtual_tool": 1, "filament_id": "PLA-Yellow"},
        ])
        with self.assertRaises(AnycubicTopologyError):
            validate_virtual_materials([{"slot": 1}])

    def test_kobra_x_ace_family_and_unknowns_are_not_slot_approval(self):
        original = known_ace_family("Anycubic Kobra X", "ACE Pro")
        self.assertFalse(original["compatible"])
        second = known_ace_family("Kobra X", "ACE 2 Pro")
        self.assertTrue(second["compatible"])
        self.assertFalse(second["physical_mapping_verified"])
        self.assertIsNone(known_ace_family("Kobra 3", "ACE 2 Pro")["compatible"])


if __name__ == "__main__":
    unittest.main()
