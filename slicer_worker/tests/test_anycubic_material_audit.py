"""Model-local Anycubic G-code audit refuses purge-only or misrouted tools."""
from unittest import TestCase

from slicer_worker.anycubic_material_audit import audit_kobra_x_four_object_deposition
from slicer_worker.runner import WorkerError


def four_regions(*, wrong=False):
    rows = ["G90", "M83"]
    for index, x in enumerate((65, 105, 145, 185)):
        rows.append("T%d" % (2 if wrong and index == 3 else index))
        for step in range(10):
            rows.append("G1 X%.3f Y%.3f E0.22" % (x + step * 0.1, 100 + step * 0.1))
    return "\n".join(rows).encode()


class AnycubicSourceLocalDepositionTests(TestCase):
    def test_four_independent_model_footprints_require_matching_tools(self):
        actual = audit_kobra_x_four_object_deposition(four_regions())
        self.assertEqual(actual["model_tool_positive_moves"], (10, 10, 10, 10))
        self.assertFalse(actual["hardware_mapping_verified"])

    def test_wrong_tool_in_fourth_model_fails_even_with_all_tools_selected(self):
        with self.assertRaisesRegex(WorkerError, "exclusive"):
            audit_kobra_x_four_object_deposition(four_regions(wrong=True))

    def test_purge_tower_only_cannot_satisfy_source_model_deposition(self):
        gcode = b"G90\nM83\n" + b"".join(
            ("T%d\n" % n + "G1 X250 Y200 E1\n" * 10).encode()
            for n in range(4)
        )
        with self.assertRaisesRegex(WorkerError, "footprints"):
            audit_kobra_x_four_object_deposition(gcode)

    def test_contained_painted_negative_keeps_solid_caps_but_rejects_cutter_extrusion(self):
        from slicer_worker.anycubic_material_audit import audit_region_cube
        def candidate(*, inside_cutter=False):
            rows = ["G90", "M83", "T0"]
            for index in range(10):
                rows.extend(["G0 X65 Y100 Z10", "G1 X85 Y100 E0.2"])
            # Both planes legitimately remain solid for a negative volume
            # entirely contained between Z=2 and Z=18.
            for z in (1, 19):
                rows.extend([f"G0 X71 Y110 Z{z}", "G1 X79 Y110 E0.2"])
            if inside_cutter:
                rows.extend(["G0 X71 Y110 Z10", "G1 X79 Y110 E0.2"])
            return "\n".join(rows).encode()
        clean = candidate()
        self.assertEqual(
            audit_region_cube(clean, negative=True, contained=True)["interior_mm"],
            0)
        with self.assertRaises(WorkerError):
            audit_region_cube(clean, negative=True)
        dirty = candidate(inside_cutter=True)
        with self.assertRaises(WorkerError):
            audit_region_cube(dirty, negative=True, contained=True)
        self.assertGreater(
            audit_region_cube(dirty, negative=False, contained=True)["interior_mm"],
            5)
        with self.assertRaises(WorkerError):
            audit_region_cube(clean, negative=True, contained="yes")

    def test_wipe_tower_audit_counts_real_deposition_not_comment_or_retraction(self):
        from slicer_worker.anycubic_material_audit import audit_wipe_tower_footprint
        code = ("G90\nM83\n; G1 X30 Y30 E100\n"
                "G1 X29 Y29 Z2\nG1 X30 Y30 E0.8\n"
                "G1 X31 Y31 E0.7\nG1 X31 Y31 E-0.4\n"
                "G1 X220 Y205 E0.0\nG1 X221 Y205 E0.5\n").encode()
        local = audit_wipe_tower_footprint(code, x=30, y=30)
        remote = audit_wipe_tower_footprint(code, x=220, y=205)
        self.assertEqual(local["positive_moves"], 2)
        self.assertEqual(remote["positive_moves"], 1)
        self.assertGreater(local["extrusion_length_mm"], remote["extrusion_length_mm"])
        with self.assertRaisesRegex(WorkerError, "tower audit target"):
            audit_wipe_tower_footprint(code, x=300, y=30)

    def test_eight_virtual_tool_grid_requires_source_local_deposits(self):
        rows = ["G90", "M83"]
        for row, y in enumerate((100, 160)):
            for column, x in enumerate((65, 105, 145, 185)):
                idx = row * 4 + column
                rows.append("T%d" % idx)
                for n in range(8):
                    rows.append("G1 X%.2f Y%.2f E0.16" % (x+n*.15,y+n*.15))
        raw = "\n".join(rows).encode()
        proof = audit_kobra_x_four_object_deposition(raw,grid_rows=2)
        self.assertEqual(proof["model_tool_positive_moves"],(8,)*8)
        self.assertFalse(proof["hardware_mapping_verified"])
        with self.assertRaisesRegex(WorkerError,"exclusive"):
            audit_kobra_x_four_object_deposition(raw.replace(b"T7", b"T6"), grid_rows=2)

    def test_flush_audit_counts_only_positive_stationary_extrusion(self):
        from slicer_worker.anycubic_material_audit import audit_stationary_flush_extrusion
        code = ("G90\nM83\nT0\nG1 E5\nG1 X30 E2\n"
                "G1 E-2\nT1\nG1 E3\nG92 E0\nM82\n"
                "G1 E5\nG1 E4\n").encode()
        report = audit_stationary_flush_extrusion(code)
        self.assertEqual(report["toolchanges"],1)
        self.assertEqual(report["stationary_positive_e_commands"],3)
        self.assertEqual(report["stationary_positive_e_mm"],13.0)
        self.assertEqual(report["per_tool_mm"],{"0":5.0,"1":8.0})

    def test_stationary_extrusion_at_each_model_cannot_prove_material_deposition(self):
        rows = ["G90", "M83"]
        for index, x in enumerate((65, 105, 145, 185)):
            rows.extend(["T%d" % index, "G0 X%d Y100" % x])
            rows.extend(["G1 X%d Y100 E0.22" % x] * 10)
        with self.assertRaisesRegex(WorkerError, "footprints"):
            audit_kobra_x_four_object_deposition("\n".join(rows).encode())

    def test_multi_painted_cubes_require_disjoint_local_palettes(self):
        from slicer_worker.anycubic_material_audit import audit_multi_painted_cubes
        rows = ["G90", "M83"]
        for tool, x in enumerate((75, 75, 165, 165)):
            rows.extend(["T%d" % tool, "G0 X%d Y110" % x])
            rows.extend("G1 X%.2f Y110 E0.2" % (x + (i+1)*.1)
                        for i in range(12))
        raw = "\n".join(rows).encode()
        proof = audit_multi_painted_cubes(raw)
        self.assertEqual(proof["model_tool_positive_moves"],
                         [{0: 12, 1: 12}, {2: 12, 3: 12}])
        self.assertFalse(proof["physical_ace_mapping_verified"])
        with self.assertRaisesRegex(WorkerError, "Unexpected logical material"):
            audit_multi_painted_cubes(raw.replace(b"T3", b"T1"))
        with self.assertRaisesRegex(WorkerError, "Missing native"):
            audit_multi_painted_cubes(raw.replace(b"E0.2", b"E0"))

    def test_support_tool_on_other_painted_model_is_not_misclassified_as_wall_colour(self):
        from slicer_worker.anycubic_material_audit import audit_multi_painted_cubes
        rows = ["G90", "M83", "; FEATURE: Outer wall"]
        for tool, x in enumerate((75, 75, 165, 165)):
            rows.extend([f"T{tool}", f"G0 X{x} Y110"])
            for n in range(12):
                rows.append(f"G1 X{x + (n+1)*.1:.2f} Y110 E0.2")
        # The native support generator can use T0 for support beneath the
        # independently painted T2/T3 model. It is not a wrong wall colour.
        rows.extend(["; FEATURE: Support", "T0", "G0 X165 Y110",
                     "G1 X166 Y110 E0.2"])
        raw = "\n".join(rows).encode()
        with self.assertRaisesRegex(WorkerError, "Unexpected logical material"):
            audit_multi_painted_cubes(raw)
        proof = audit_multi_painted_cubes(raw, exclude_support_paths=True)
        self.assertEqual(proof["model_tool_positive_moves"],
                         [{0: 12, 1: 12}, {2: 12, 3: 12}])
        # A wrong model-wall tool must still fail even in support mode.
        wrong = raw + b"\n; FEATURE: Outer wall\nT0\nG0 X165 Y110\nG1 X166 Y110 E0.2\n"
        with self.assertRaisesRegex(WorkerError, "Unexpected logical material"):
            audit_multi_painted_cubes(wrong, exclude_support_paths=True)
        with self.assertRaises(WorkerError):
            audit_multi_painted_cubes(raw, exclude_support_paths="yes")

    def test_seam_audit_counts_real_outer_wall_starts_not_travel_or_comment(self):
        from slicer_worker.anycubic_material_audit import audit_anycubic_cube_seam_starts
        rows = ["G90", "M83", "T0", "; FEATURE: Outer wall"]
        for layer in range(15):
            rows.extend(["G0 X85 Y110 Z%.2f" % (2 + layer * .25),
                         "G1 X84 Y110 E0.2"])
        right = audit_anycubic_cube_seam_starts("\n".join(rows).encode())
        self.assertEqual(right["sampled_layers"], 15)
        self.assertEqual(right["right_face_starts"], 15)
        self.assertEqual(right["left_face_starts"], 0)
        self.assertFalse(right["physical_seam_fidelity_verified"])
        left = audit_anycubic_cube_seam_starts(
            "\n".join(rows).replace("X85", "X65").replace("X84", "X66").encode())
        self.assertEqual(left["left_face_starts"], 15)
        with self.assertRaisesRegex(WorkerError, "enough external-wall"):
            audit_anycubic_cube_seam_starts(
                "\n".join(rows).replace("Outer wall", "Internal infill").encode())
        with self.assertRaisesRegex(WorkerError, "enough external-wall"):
            audit_anycubic_cube_seam_starts(
                "\n".join(rows).replace("G1 X84 Y110 E0.2", "G1 E0.2").encode())
