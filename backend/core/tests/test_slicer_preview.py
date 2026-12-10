from django.test import SimpleTestCase
from core.slicer_preview import generated_preview


class SlicerPreviewTests(SimpleTestCase):

    def test_bambu_total_filament_headers_report_length_and_mass_not_mislabeled_volume(self):
        raw = """; HEADER_BLOCK_START
; BambuStudio 02.09.01.70
; estimated printing time (normal mode) = 42m 34s
; total filament length [mm] : 3877.84
; total filament volume [cm^3] : 9327.30
; total filament weight [g] : 11.57
; filament_diameter: 1.75
; HEADER_BLOCK_END
G90
M83
G1 X0 Y0 Z0.2
G1 X5 Y0 E1
"""
        result = generated_preview(raw)
        self.assertEqual(result["filament_mm"], 3877.84)
        self.assertEqual(result["filament_g"], 11.57)
        self.assertIsNone(result["filament_cm3"])
        self.assertEqual(result["estimated_time_seconds"], 2554)
    def test_extracts_native_duration_filament_and_extrusion_features(self):
        raw = """; estimated printing time (normal mode) = 1h 20m 30s
; filament used [mm] = 1520.0
; filament used [g] = 4.8
; filament used [cm3] = 3.9
G90
M82
G1 X10 Y10 Z0.2 F1200
;TYPE:Outer wall
G1 X20 Y10 E0.6
G1 X20 Y20 E1.2
G1 Z0.4
;TYPE:Sparse infill
G1 X10 Y20 E2.0
"""
        result = generated_preview(raw)
        self.assertEqual(result["estimated_time_seconds"], 4830)
        self.assertEqual(result["filament_mm"], 1520.0)
        self.assertEqual(result["filament_g"], 4.8)
        self.assertEqual(result["filament_cm3"], 3.9)
        self.assertEqual(result["layers"], [0.2, 0.4])
        self.assertEqual(result["layer_count"], 2)
        self.assertEqual(result["segment_count"], 3)
        self.assertEqual(result["feature_counts"]["Outer wall"], 2)

    def test_existing_orca_and_creality_filament_headers_remain_unchanged(self):
        cases = [
            ("Orca", """; estimated printing time (normal mode) = 1h 20m 30s
; filament used [mm] = 1520.0
; filament used [g] = 4.8
; filament used [cm3] = 3.9
"""),
            ("Creality", """; filament used [mm] = 1520.0
; filament used [g] = 4.8
; filament used [cm3] = 3.9
"""),
        ]
        for engine, raw in cases:
            with self.subTest(engine=engine):
                result = generated_preview(raw)
                self.assertEqual(result["filament_mm"], 1520.0)
                self.assertEqual(result["filament_g"], 4.8)
                self.assertEqual(result["filament_cm3"], 3.9)
        self.assertEqual(generated_preview(cases[0][1])["estimated_time_seconds"], 4830)

    def test_native_line_width_is_preserved_for_3d_filament_geometry(self):
        result = generated_preview(
            "G90\nM83\nG1 Z0.2 X10 Y10\n"
            ";WIDTH:0.46\n;TYPE:Outer wall\nG1 X20 E1.0\n"
            ";WIDTH:999\nG1 X30 E1.0\n"
        )
        self.assertEqual(len(result["segments"]), 2)
        self.assertEqual(result["segments"][0][6], 0.46)
        self.assertEqual(result["segments"][1][6], 0.46)
        self.assertEqual(result["feature_counts"]["Outer wall"], 2)

    def test_dense_preview_budget_is_bounded(self):
        from core.slicer_preview import MAX_SEGMENTS
        self.assertGreater(MAX_SEGMENTS, 6000)
        self.assertLessEqual(MAX_SEGMENTS, 100000)

    def test_missing_metadata_is_unknown_not_guessed(self):
        result = generated_preview("G1 X2 Y3 E1\n")
        self.assertIsNone(result["estimated_time_seconds"])
        self.assertIsNone(result["filament_g"])

    def test_relative_extrusion_and_g92_reset(self):
        result = generated_preview(
            "M83\nG1 Z0.2\nG1 X10 E1\nG1 X20 E0.5\nG92 E0\nG1 X30 E1\n"
        )
        self.assertEqual(result["segment_count"], 3)

    def test_native_arc_extrusion_is_rendered_as_curved_path_not_chord(self):
        import math
        result=generated_preview(
            "G90\nM83\nG1 X10 Y0 Z0.2\n"
            ";TYPE:Outer wall\nG3 X0 Y10 I-10 J0 E1\n"
        )
        self.assertGreater(result["segment_count"], 20)
        self.assertFalse(result["sampled"])
        self.assertEqual(result["layers"],[0.2])
        path=result["segments"]
        self.assertEqual(path[0][:2],[10.0,0.0])
        self.assertEqual(path[-1][2:4],[0.0,10.0])
        self.assertTrue(all(abs(math.hypot(point[2],point[3])-10)<0.01
                            for point in path))
        self.assertEqual(result["feature_counts"]["Outer wall"],len(path))

    def test_radius_format_arc_and_absolute_arc_centres(self):
        radius=generated_preview(
            "G90\nM83\nG1 X10 Y0 Z0.2\n"
            "G3 X0 Y10 R10 E1\n"
        )
        self.assertGreater(len(radius["segments"]),20)
        absolute=generated_preview(
            "G90\nG90.1\nM83\nG1 X10 Y0 Z0.2\n"
            "G3 X0 Y10 I0 J0 E1\n"
        )
        self.assertGreater(len(absolute["segments"]),20)
        self.assertEqual(radius["unresolved_arc_moves"],0)
        self.assertEqual(absolute["unresolved_arc_moves"],0)

    def test_non_extruding_arcs_do_not_create_false_bridges(self):
        result=generated_preview(
            "G90\nM83\nG1 X10 Y0 Z0.2\n"
            "G3 X0 Y10 I-10 J0\n"
            "G1 X0 Y15 E1\n"
        )
        self.assertEqual(result["segment_count"],1)
        self.assertEqual(result["segments"][0][:4],[0.0,10.0,0.0,15.0])

    def test_malformed_arc_never_creates_straight_extrusion_chord(self):
        result=generated_preview(
            "G90\nM83\nG1 X10 Y0 Z0.2\n"
            "G2 X30 Y10 R1 E1\n"
            "G1 X32 Y10 E1\n"
        )
        self.assertEqual(result["segment_count"],1)
        self.assertEqual(result["segments"][0][:4],[30.0,10.0,32.0,10.0])

    def test_truncated_scan_never_claims_complete_layer_count(self):
        result = generated_preview("G1 X2 Y3 E1\n", truncated=True)
        self.assertIsNone(result["layer_count"])
        self.assertTrue(result["sampled"])

    def test_explicit_tool_changes_are_preserved_for_multicolour_review(self):
        raw = ("G90\nM83\nG1 X0 Y0 Z0.2\n"
               "T0\nG1 X10 Y0 E1\n"
               "T1\nG1 X10 Y10 E1\n")
        output = generated_preview(raw)
        self.assertEqual(output["observed_tools"], [0, 1])
        self.assertEqual([segment[7] for segment in output["segments"]], [0, 1])

    def test_missing_tool_identity_is_not_inferred_from_colour_or_moves(self):
        output = generated_preview("G90\nM83\nG1 X0 Y0 Z0.2\nG1 X10 Y0 E1\n")
        self.assertEqual(output["observed_tools"], [])
        self.assertEqual(output["segments"][0][7], None)

    def test_cura_native_header_and_preview_keep_original_feature_labels(self):
        from core.slicer_preview_features import overview_family, overview_priority
        from core.slicer_layer_preview import exact_layer_toolpaths
        native = (
            ";FLAVOR:Marlin\n;TIME:286\n;Filament used: 0.0817279m\n"
            ";TARGET_MACHINE.NAME:Creality Ender-3\n;Generated with Cura_SteamEngine 5.14.0\n"
            "G90\nM83\nG0 X10 Y10 Z0.12\n"
            ";TYPE:WALL-INNER\nG1 X15 E1\n"
            ";TYPE:WALL-OUTER\nG1 Y15 E1\n"
            ";TYPE:SKIN\nG1 X10 E1\n"
        )
        report = generated_preview(iter(native.splitlines()))
        self.assertEqual(report["estimated_time_seconds"], 286)
        self.assertEqual(report["filament_mm"], 81.73)
        self.assertEqual(report["layers"], [0.12])
        self.assertEqual(report["feature_counts"], {"WALL-INNER": 1, "WALL-OUTER": 1, "SKIN": 1})
        self.assertEqual(overview_family("WALL-OUTER"), "shell")
        self.assertEqual(overview_priority("WALL-OUTER"), 0)
        self.assertEqual(overview_family("WALL-INNER"), "inner")
        self.assertEqual(overview_family("SKIN"), "skin")
        exact = exact_layer_toolpaths(native, 0.12)
        self.assertEqual({segment[5] for segment in exact["segments"]},
                         {"WALL-INNER", "WALL-OUTER", "SKIN"})

    def test_only_native_cura_headers_accept_short_time_and_metre_values(self):
        source = ";TIME:19\n;Filament used: 0.21m, 0.192m\n"
        self.assertIsNone(generated_preview(source)["filament_mm"])
        self.assertIsNone(generated_preview(source)["estimated_time_seconds"])
        late_label = source + "G90\n;Generated with Cura_SteamEngine 5.14.0\n"
        self.assertIsNone(generated_preview(late_label)["filament_mm"])
        result = generated_preview(source + ";Generated with Cura_SteamEngine 5.14.0\n")
        self.assertEqual(result["estimated_time_seconds"], 19)
        self.assertEqual(result["filament_mm"], 402)

    def test_cura_malformed_filament_token_is_ignored(self):
        raw = ";Filament used: 0.21m0.192m\n;Generated with Cura_SteamEngine 5.14.0\n"
        self.assertIsNone(generated_preview(raw)["filament_mm"])

    def test_cura_header_after_makervault_thumbnails_recovers_benchy_estimates(self):
        thumbnail = "; thumbnail begin 300x300 24852\n" + ("; " + "A" * 76 + "\n") * 327 + "; thumbnail end\n"
        source = thumbnail + (";FLAVOR:Marlin\n;TIME:7842\n;Filament used: 4.52351m\n"
                              ";Generated with Cura_SteamEngine 5.14.0\nG90\n;TIME_ELAPSED:7842.5\n")
        for candidate in (source, iter(source.splitlines())):
            result = generated_preview(candidate)
            self.assertEqual(result["estimated_time_seconds"], 7842)
            self.assertEqual(result["filament_mm"], 4523.51)
            self.assertIsNone(result["filament_g"])
        from core.slicer_cura_gcode_metadata import native_cura_material_estimates
        self.assertEqual(native_cura_material_estimates(source.encode(), {
            0: {"diameter_mm": 1.75, "density_g_cm3": 1.24},
        }), {"filament_mm": 4523.51, "filament_cm3": 10.88, "filament_g": 13.49})

    def test_cura_griffin_weight_uses_the_density_of_the_correct_tool(self):
        from core.slicer_cura_gcode_metadata import native_cura_material_estimates
        source = (b";FLAVOR:Griffin\n;GENERATOR.NAME:Cura_SteamEngine\n"
                  b";EXTRUDER_TRAIN.1.MATERIAL.VOLUME_USED:2100\n"
                  b";EXTRUDER_TRAIN.0.MATERIAL.VOLUME_USED:400\n;PRINT.TIME:86\nG90\n")
        result = generated_preview(source.decode())
        self.assertEqual(result["estimated_time_seconds"], 86)
        self.assertEqual(result["filament_cm3"], 2.5)
        props = {0: {"diameter_mm": 2.85, "density_g_cm3": 1.24},
                 1: {"diameter_mm": 2.85, "density_g_cm3": 1.05}}
        self.assertEqual(native_cura_material_estimates(source, props)["filament_g"], 2.7)
        self.assertNotIn("filament_g", native_cura_material_estimates(source, {0: props[0]}))
        only_second = source.replace(b";EXTRUDER_TRAIN.0.MATERIAL.VOLUME_USED:400\n", b"")
        self.assertEqual(native_cura_material_estimates(only_second, props)["filament_g"], 2.21)
