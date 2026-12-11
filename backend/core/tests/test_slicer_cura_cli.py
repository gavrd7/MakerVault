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
        self.assertEqual(args[:4], ("slice", "--force-read-parent", "-j", "definitions/creality_test.def.json"))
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

    def test_distinct_global_extruder_and_model_scopes(self):
        args = build_cura_cli_plan(
            definition="printer.def.json",
            meshes=[
                CuraMesh("first.stl", 0, {"infill_sparse_density": 20}),
                CuraMesh("second.stl", 1, {"infill_sparse_density": 50}),
            ],
            output="result.gcode",
            settings={"layer_height": 0.2},
            extruder_count=2,
            extruder_settings={
                0: {"material_print_temperature": 210},
                1: {"material_print_temperature": 220},
            },
        )
        self.assertEqual(
            args,
            ("slice", "--force-read-parent", "-j", "definitions/printer.def.json",
             "-s", "layer_height=0.2",
             "-e0", "-s", "material_print_temperature=210",
             "-e1", "-s", "material_print_temperature=220",
             "-e0", "-l", "models/first.stl", "-s", "infill_sparse_density=20",
             "-e1", "-l", "models/second.stl", "-s", "infill_sparse_density=50",
             "-o", "output/result.gcode"),
        )

    def test_invalid_extruder_settings_fail_closed(self):
        for invalid in ({2: {"speed_print": 50}}, {"0": {"speed_print": 50}},
                        {True: {"speed_print": 50}}, {0: {"machine_start_gcode": "G28"}}):
            with self.subTest(invalid=invalid), self.assertRaises(CuraCLIError):
                build_cura_cli_plan(
                    definition="printer.def.json", meshes=[CuraMesh("model.stl")],
                    output="result.gcode", extruder_count=2, extruder_settings=invalid,
                )
