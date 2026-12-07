"""Bounded CuraEngine CLI command planning tests."""
from django.test import SimpleTestCase

from core.slicer_cura_cli import CuraCLIError, CuraMesh, build_cura_cli_plan


class CuraCLIPlanTests(SimpleTestCase):
    def test_multi_model_and_extruders(self):
        args = build_cura_cli_plan(
            definition="creality_test.def.json",
            meshes=[CuraMesh("left.stl", 0), CuraMesh("right.stl", 1)],
            output="plate.gcode",
            extruder_count=2,
            settings={"layer_height": 0.2, "support_enable": True},
        )
        self.assertEqual(args[:3], ("slice", "-j", "definitions/creality_test.def.json"))
        self.assertIn("-e0", args)
        self.assertIn("-e1", args)
        self.assertEqual(args[-2:], ("-o", "output/plate.gcode"))
        self.assertIn("support_enable=true", args)

    def test_reject_model_traversal_and_bad_extruder(self):
        with self.assertRaises(CuraCLIError):
            build_cura_cli_plan(
                definition="printer.def.json", meshes=[CuraMesh("../a.stl")], output="a.gcode"
            )
        with self.assertRaises(CuraCLIError):
            build_cura_cli_plan(
                definition="printer.def.json", meshes=[CuraMesh("a.stl", 3)],
                extruder_count=2, output="a.gcode"
            )

    def test_reject_script_and_nonfinite_settings(self):
        for settings in (
            {"machine_start_gcode": "G28"},
            {"layer_height": float("nan")},
            {"malicious\nkey": "x"},
            {"layer_height": "a\nb"},
            {"layer_height": {"unsupported": True}},
        ):
            with self.subTest(settings=settings), self.assertRaises(CuraCLIError):
                build_cura_cli_plan(
                    definition="printer.def.json", meshes=[CuraMesh("a.stl")],
                    output="a.gcode", settings=settings
                )

    def test_no_models(self):
        with self.assertRaises(CuraCLIError):
            build_cura_cli_plan(definition="printer.def.json", meshes=[], output="a.gcode")

    def test_reject_invalid_output_and_definition(self):
        for definition, output in (("../printer.def.json", "a.gcode"),
                                   ("printer.def.json", "../a.gcode")):
            with self.assertRaises(CuraCLIError):
                build_cura_cli_plan(
                    definition=definition, meshes=[CuraMesh("model.stl")], output=output
                )
