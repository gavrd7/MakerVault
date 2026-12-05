"""Safety regression tests for Anycubic Next virtual and physical material separation."""
import unittest

from core.slicer_anycubic_topology import (
    AnycubicTopologyError, inspect_native_topology, validate_virtual_materials, known_ace_family,
    qualified_kobra_x_offline_palette, documented_kobra_x_material_capacity,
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


    def test_documented_expandable_capacity_is_not_native_approval(self):
        for units, expected in ((0, 3), (1, 7), (2, 11), (3, 15), (4, 19)):
            with self.subTest(units=units):
                result = documented_kobra_x_material_capacity(units)
                self.assertEqual(result["documented_maximum_materials"], expected)
                self.assertEqual(result["external_feeder_units"], units)
                self.assertFalse(result["native_slicer_capacity_verified"])
                self.assertFalse(result["physical_slot_mapping_verified"])
                self.assertFalse(result["printer_submission_verified"])
        for units in (-1, 5, True, 1.5, "4", None):
            with self.subTest(invalid=units), self.assertRaises(AnycubicTopologyError):
                documented_kobra_x_material_capacity(units)

    def test_exact_native_kobra_x_allows_offline_tools_without_ace_mapping(self):
        native = {"name":"Anycubic Kobra X 0.4 nozzle",
                  "nozzle_diameter":["0.4"],"single_extruder_multi_material":"1"}
        result = qualified_kobra_x_offline_palette(
            native,"2.0.0.7",material_count=4)
        self.assertEqual(result["topology"],"single_nozzle_changer")
        self.assertEqual(result["maximum_virtual_tools"],4)
        self.assertFalse(result["physical_slot_mapping_verified"])
        self.assertFalse(result["printer_submission_verified"])
        for version in ("2.0.0.8","2.0.0"):
            with self.subTest(version=version), self.assertRaises(AnycubicTopologyError):
                qualified_kobra_x_offline_palette(native,version,material_count=2)
        with self.assertRaisesRegex(AnycubicTopologyError,"two to four"):
            qualified_kobra_x_offline_palette(native,"2.0.0.7",material_count=5)
        with self.assertRaisesRegex(AnycubicTopologyError,"Only the Kobra X"):
            qualified_kobra_x_offline_palette(
                {**native,"name":"Anycubic Kobra S1"},"2.0.0.7",material_count=2)


    def test_expanded_palette_requires_separate_review_and_stays_bounded(self):
        native = {"name": "Anycubic Kobra X 0.4 nozzle", "nozzle_diameter": ["0.4"],
                  "single_extruder_multi_material": "1"}
        for count in range(5, 9):
            with self.assertRaises(AnycubicTopologyError):
                qualified_kobra_x_offline_palette(native, "2.0.0.7", material_count=count)
            result = qualified_kobra_x_offline_palette(
                native, "2.0.0.7", material_count=count, reviewed_expansion=True)
            self.assertEqual(result["maximum_virtual_tools"], 8)
            self.assertFalse(result["physical_slot_mapping_verified"])
        with self.assertRaises(AnycubicTopologyError):
            qualified_kobra_x_offline_palette(
                native, "2.0.0.7", material_count=9, reviewed_expansion=True)

    def test_full_palette_requires_both_receipts(self):
        native = {"name": "Anycubic Kobra X 0.4 nozzle", "nozzle_diameter": ["0.4"],
                  "single_extruder_multi_material": "1"}
        for count in range(9, 17):
            for gates in ({"reviewed_expansion": True}, {"reviewed_full_expansion": True}):
                with self.assertRaises(AnycubicTopologyError):
                    qualified_kobra_x_offline_palette(native, "2.0.0.7", material_count=count, **gates)
            result = qualified_kobra_x_offline_palette(
                native, "2.0.0.7", material_count=count,
                reviewed_expansion=True, reviewed_full_expansion=True)
            self.assertEqual(result["maximum_virtual_tools"], 16)
            self.assertFalse(result["printer_submission_verified"])
        with self.assertRaises(AnycubicTopologyError):
            qualified_kobra_x_offline_palette(native, "2.0.0.7", material_count=17,
                reviewed_expansion=True, reviewed_full_expansion=True)


if __name__ == "__main__":
    unittest.main()
