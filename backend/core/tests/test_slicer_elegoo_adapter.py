"""Native Elegoo CANVAS input contract: no firmware routing or stored mutations."""
import json
from django.test import SimpleTestCase

from core.slicer_elegoo_adapter import native_canvas_topology, prepare_canvas_process
from core.slicer_profiles import SlicerProfileError


def blob(value):
    return json.dumps(value, separators=(",", ":")).encode("utf-8")


class NativeElegooCanvasAdapterTests(SimpleTestCase):
    def setUp(self):
        self.machine = {
            "name": "Elegoo Centauri Carbon 2 0.4 nozzle",
            "nozzle_diameter": ["0.4"], "support_mms": "1",
            "change_filament_gcode": "M6211 T[next_extruder]",
        }
        self.process = {"name": "0.20mm Standard @Elegoo CC2 0.4 nozzle",
                        "enable_prime_tower": "1"}
        self.materials = [
            {"name": "PLA A", "filament_diameter": ["1.75"],
             "compatible_printers": [self.machine["name"]]},
            {"name": "PLA B", "filament_diameter": ["1.75"],
             "compatible_printers": [self.machine["name"]]},
        ]

    def prepare(self, machine=None, materials=None, colours=None):
        return prepare_canvas_process(
            blob(self.machine if machine is None else machine), blob(self.process),
            [blob(m) for m in (self.materials if materials is None else materials)],
            ["#7c7d7e", "#FADD4D"] if colours is None else colours,
        )

    def test_two_tool_native_vectors_preserve_original_profile(self):
        original = blob(self.process)
        result = json.loads(self.prepare())
        self.assertEqual(result["filament_self_index"], ["1", "2"])
        self.assertEqual(result["filament_diameter"], ["1.75", "1.75"])
        self.assertEqual(result["filament_colour"], ["#7C7D7E", "#FADD4D"])
        self.assertEqual(result["filament_extruder_variant"],
                         ["Direct Drive Standard"] * 2)
        self.assertEqual(result["enable_prime_tower"], "1")
        self.assertEqual(blob(self.process), original)
        self.assertEqual(native_canvas_topology(blob(self.machine)),
                         "single_nozzle_changer")

    def test_three_tool_order_follows_owned_palette(self):
        sources = self.materials + [
            {"name": "PLA C", "filament_diameter": ["1.75"],
             "compatible_printers": [self.machine["name"]]}]
        result = json.loads(self.prepare(
            materials=sources, colours=["#111111", "#222222", "#333333"]))
        self.assertEqual(result["filament_self_index"], ["1", "2", "3"])
        self.assertEqual(result["filament_colour"],
                         ["#111111", "#222222", "#333333"])

    def test_cc2_has_four_real_canvas_lanes_not_sixteen_virtual_tools(self):
        materials = self.materials + [
            {"name": f"PLA {index}", "filament_diameter": ["1.75"],
             "compatible_printers": [self.machine["name"]]}
            for index in range(2, 4)
        ]
        swatches = ["#7C7D7E", "#FADD4D", "#2B83C5", "#DF4E66"]
        result = json.loads(self.prepare(materials=materials, colours=swatches))
        self.assertEqual(result["filament_self_index"], ["1", "2", "3", "4"])
        with self.assertRaisesRegex(SlicerProfileError, "four filament lanes"):
            self.prepare(
                materials=materials + [self.materials[0]],
                colours=swatches + ["#FFFFFF"])

    def test_valid_official_extruder_variants_are_not_hardcoded_to_one_name(self):
        materials = [self.materials[0],
                     {**self.materials[1],
                      "filament_extruder_variant": ["Direct Drive Hardened"]}]
        result = json.loads(self.prepare(materials=materials))
        self.assertEqual(result["filament_extruder_variant"],
                         ["Direct Drive Standard", "Direct Drive Hardened"])

    def test_incompatible_machine_does_not_synthesize_mms(self):
        for changed in ({"support_mms": "0"}, {"nozzle_diameter": ["0.4", "0.4"]},
                        {"nozzle_diameter": ["NaN"]}):
            with self.subTest(changed=changed), self.assertRaises(SlicerProfileError):
                self.prepare(machine={**self.machine, **changed})

    def test_missing_colour_is_not_silently_replaced_with_generic_orange(self):
        with self.assertRaisesRegex(SlicerProfileError, "filament colour"):
            self.prepare(colours=["#123456", None])
        result = json.loads(self.prepare(
            materials=[self.materials[0],
                       {**self.materials[1], "default_filament_colour": ["#FADD4D"]}],
            colours=["#123456", None]))
        self.assertEqual(result["filament_colour"], ["#123456", "#FADD4D"])

    def test_bad_filament_vectors_and_ownership_fail_closed(self):
        for changed in (
            {"filament_diameter": ["NaN"]},
            {"filament_diameter": []},
            {"filament_extruder_variant": ["Other\nDrive"]},
            {"compatible_printers": ["Another printer"]},
        ):
            materials = [self.materials[0], {**self.materials[1], **changed}]
            with self.subTest(changed=changed), self.assertRaises(SlicerProfileError):
                self.prepare(materials=materials)
        with self.assertRaises(SlicerProfileError):
            self.prepare(colours=["#FFFFFF", "not-a-colour"])
        with self.assertRaises(SlicerProfileError):
            self.prepare(materials=self.materials[:1], colours=["#FFFFFF"])
