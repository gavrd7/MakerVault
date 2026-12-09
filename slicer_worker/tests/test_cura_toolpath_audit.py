"""Real CuraEngine multi-tool evidence must distinguish motion from deposition."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from slicer_worker.cura_placed_plate import CuraPlate, CuraPlacementError
from slicer_worker.cura_toolpath_audit import audit_cura_prepared_nozzle, inspect_cura_gcode_tools
from slicer_worker.runner import WorkerError


class CuraToolpathAuditTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.file = Path(temp.name) / "output.gcode"

    def _inspect(self, data):
        self.file.write_bytes(data)
        return inspect_cura_gcode_tools(self.file)

    def test_absolute_extrusion_uses_distinct_native_tools(self):
        result = self._inspect(
            b"G90\nM82\nG92 E0\n"
            b"G0 X0 Y0\nG1 X10 Y0 E1\nG1 X10 Y10 E2\n"
            b"T1\nG92 E0\nG0 X35 Y0\nG1 X45 Y0 E1\n"
        )
        self.assertEqual(result["deposition_moves"], {0: 2, 1: 1})
        self.assertEqual(result["tool_change_counts"], {1: 1})
        self.assertGreater(result["deposition_bounds_xy"][1]["min"][0], 25)

    def test_retract_and_prime_without_xy_do_not_count(self):
        result = self._inspect(
            b"G90\nM82\nG92 E0\n"
            b"G1 X1 Y1 E1\nG1 E-1\nG1 E1\n"
            b"G1 X2 Y1 E0\nG1 X3 Y1 E2\n"
        )
        self.assertEqual(result["deposition_moves"], {0: 2})

    def test_relative_extrusion_and_xy_motion(self):
        result = self._inspect(
            b"G91\nM83\n"
            b"G1 X10 Y0 E0.1\nG1 X0 Y10 E0.5\n"
            b"G1 X10 Y0 E-2\nG1 X10 Y0 E0.2\n"
        )
        self.assertEqual(result["deposition_moves"], {0: 3})
        self.assertEqual(result["deposition_bounds_xy"][0]["max"], [30, 10])

    def test_flow_observer_reports_actual_feature_layer_and_positive_delta(self):
        self.file.write_bytes(
            b"G90\nM82\nG92 E0\nG0 Z0.4\n;TYPE:SKIN\nG1 X10 E.3\n"
            b"G1 E.1\nG1 E.3\nG1 X11 E.2\n"
            b"G92 Z0.5 E0\nG91\nM83\nG0 Z0.2\n;TYPE:FILL\nG1 Y2 E.15\n"
        )
        flows = []
        inspect_cura_gcode_tools(self.file, _observe_flow=lambda *sample: flows.append(sample))
        self.assertEqual(flows, [
            (0, (0., 0.), (10., 0.), .4, b"SKIN", .3),
            (0, (11., 0.), (11., 2.), .7, b"FILL", .15),
        ])

    def test_spiral_vase_audit_distinguishes_rising_walls_from_planar_or_broken_paths(self):
        from slicer_worker.cura_toolpath_audit import audit_cura_spiral_vase, CuraSpiralPathError

        raw = (b"G90\nM83\n;LAYER:0\n;TYPE:SKIN\nG1 X1 Y1 Z0.2 E1\n"
               b";LAYER:1\n;TYPE:WALL-OUTER\nG1 X2 Z0.25 E1\nG1 Y2 Z0.30 E1\n"
               b"G1 X1 Z0.35 E1\nG1 Y1 Z0.40 E1\n"
               b";LAYER:2\nG1 X2 Z0.45 E1\nG1 Y2 Z0.50 E1\nG1 X1 Z0.55 E1\nG1 Y1 Z0.60 E1\n")
        self.file.write_bytes(raw)
        audit_cura_spiral_vase(self.file, bottom_layers=1)
        for invalid in (raw.replace(b";TYPE:SKIN", b";TYPE:WALL-OUTER"),
                        raw.replace(b";LAYER:2", b";LAYER:3"),
                        raw.replace(b";LAYER:2", b";LAYER:2\nG0 X40 Y40"),
                        raw.replace(b"Z0.55", b"Z0.25"),
                        raw.replace(b";LAYER:2", b";LAYER:2\n;TYPE:FILL")):
            with self.subTest(data=invalid), self.assertRaises(CuraSpiralPathError):
                self.file.write_bytes(invalid)
                audit_cura_spiral_vase(self.file, bottom_layers=1)

    def test_signed_nozzle_audits_each_named_body_and_the_skirt(self):
        plate = CuraPlate(50, 50, 50, False, ((0, 0, 50, 3),))
        boxes = ((7, 7, 16, 16), (20, 20, 29, 29))
        raw = (b"G90\nM83\n;TYPE:SKIRT\nG0 X5 Y5\nG1 X35 E1\nG1 Y35 E1\nG1 X5 E1\n"
               b";MESH:input\n;TYPE:WALL-OUTER\nG0 X8 Y8\nG1 X15 E1\nG1 Y15 E1\nG1 X8 E1\n"
               b";MESH:model_1\n;TYPE:WALL-OUTER\nG0 X21 Y21\nG1 X28 E1\nG1 Y28 E1\nG1 X21 E1\n")
        self.file.write_bytes(raw)
        self.assertEqual(audit_cura_prepared_nozzle(self.file, plate, .6, boxes), [3, 3])
        for invalid in (raw.replace(b";MESH:model_1", b";MESH:input"),
                        raw.replace(b"G0 X21 Y21", b"G0 X18 Y21"),
                        raw.replace(b"G0 X5 Y5", b"G0 X0 Y5"),
                        raw.replace(b"G0 X5 Y5", b"G0 X5 Y3.1"),
                        raw[:raw.index(b";MESH:model_1")]):
            with self.subTest(invalid=invalid), self.assertRaises(CuraPlacementError):
                self.file.write_bytes(invalid)
                audit_cura_prepared_nozzle(self.file, plate, .6, boxes)

    def test_external_texture_bounds_apply_only_to_its_own_mesh_and_not_exclusions(self):
        plate = CuraPlate(50, 50, 50, False, ((0, 0, 50, 3),))
        boxes = ((7, 4, 16, 16), (20, 20, 29, 29))
        raw = (b"G90\nM83\n;MESH:input\n;TYPE:WALL-OUTER\nG0 X6.8 Y3.8\nG1 X15 E1\nG1 Y15 E1\nG1 X8 E1\n"
               b";MESH:model_1\n;TYPE:WALL-OUTER\nG0 X21 Y21\nG1 X28 E1\nG1 Y28 E1\nG1 X21 E1\n")
        self.file.write_bytes(raw)
        self.assertEqual(audit_cura_prepared_nozzle(self.file, plate, .6, boxes, adhesion="none",
                                                   object_texture_mm=[.3, 0]), [3, 3])
        for altered, limits in (
            (raw, [0, .3]),
            (raw.replace(b"X21 Y21", b"X19.8 Y21"), [.3, 0]),
            (raw.replace(b"X6.8 Y3.8", b"X6.6 Y3.8"), [.3, 0]),
        ):
            with self.subTest(altered=altered), self.assertRaises(CuraPlacementError):
                self.file.write_bytes(altered)
                audit_cura_prepared_nozzle(self.file, plate, .6, boxes, adhesion="none", object_texture_mm=limits)
        # A wall may be within the allowed texture displacement yet still
        # put the deposited bead into an exclusion or off the physical bed.
        for centre in (.2, 3.2):
            with self.subTest(centre=centre), self.assertRaises(CuraPlacementError):
                self.file.write_bytes(raw.replace(b"Y3.8", f"Y{centre}".encode()))
                audit_cura_prepared_nozzle(self.file, plate, .6, ((7, centre + .1, 16, 16), boxes[1]),
                                           adhesion="none", object_texture_mm=[.3, 0])

    def test_signed_nozzle_support_beads_stay_inside_the_signed_bed(self):
        plate = CuraPlate(50, 50, 50, False, ((0, 0, 50, 3),))
        prefix = (b"G90\nM83\n;TYPE:SKIRT\nG0 X5 Y5\nG1 X24 E1\nG1 Y24 E1\nG1 X5 E1\n"
                  b";MESH:input\n;TYPE:WALL-OUTER\nG0 X8 Y8\nG1 X15 E1\nG1 Y15 E1\nG1 X8 E1\n")
        bounds = ((7, 7, 16, 16),)
        for feature in (b"SUPPORT", b"SUPPORT-INTERFACE"):
            native = prefix + b";TYPE:" + feature + b"\nG0 X1 Y9\nG1 X20 E1\n"
            self.file.write_bytes(native)
            self.assertEqual(audit_cura_prepared_nozzle(self.file, plate, .6, bounds), [3])
            for start in (b"X0 Y9", b"X1 Y3.1"):
                with self.subTest(feature=feature, start=start), self.assertRaises(CuraPlacementError):
                    self.file.write_bytes(native.replace(b"X1 Y9", start))
                    audit_cura_prepared_nozzle(self.file, plate, .6, bounds)

    def test_plain_nozzle_plate_rejects_unrequested_adhesion_or_support(self):
        plate = CuraPlate(50, 50, 50, False, ())
        bounds = ((7, 7, 16, 16),)
        body = (b"G90\nM83\n;MESH:input\n;TYPE:WALL-OUTER\nG0 X8 Y8 Z.2\n"
                b"G1 X15 E1\nG1 Y15 E1\nG1 X8 E1\n")
        auxiliary = b"\nG0 X18 Y9\nG1 X20 E1\n"
        self.file.write_bytes(body)
        self.assertEqual(audit_cura_prepared_nozzle(self.file, plate, .6, bounds, adhesion="none", supports=False), [3])
        self.file.write_bytes(body + b";TYPE:SKIRT" + auxiliary)
        with self.assertRaisesRegex(WorkerError, "unexpected adhesion"):
            audit_cura_prepared_nozzle(self.file, plate, .6, bounds, adhesion="none", supports=False)
        self.file.write_bytes(body + b";TYPE:SUPPORT" + auxiliary)
        with self.assertRaisesRegex(WorkerError, "supports turned off"):
            audit_cura_prepared_nozzle(self.file, plate, .6, bounds, adhesion="none", supports=False)

    def test_raft_phases_cannot_hide_model_support_or_cross_signed_clearance(self):
        plate = CuraPlate(50, 50, 50, False, ((17, 8, 21, 10),))
        bounds = ((7, 7, 16, 16),)
        base = (b"G90\nM83\n;LAYER:-3\n;TYPE:SUPPORT-INTERFACE\nG0 X3 Y9 Z.3\n"
                b"G1 X8 E1\n;LAYER:-2\n;TYPE:SUPPORT\nG0 X5 Y10 Z.5\nG1 X8 E1\n")
        model = (b";LAYER:0\n;TYPE:WALL-OUTER\n;MESH:input\nG0 X8 Y8 Z.9\n"
                 b"G1 X15 E1\nG1 Y15 E1\nG1 X8 E1\n")
        support = b";TYPE:SUPPORT\nG0 X11 Y11\nG1 X12 E1\n"

        def audit(raw, *, supports=False):
            self.file.write_bytes(raw)
            return audit_cura_prepared_nozzle(self.file, plate, .4, bounds, adhesion="raft",
                                             supports=supports, raft_line_width=.8, raft_heights=(.3, .5))

        self.assertEqual(audit(base + model), [3])
        self.assertEqual(audit(base + model + support, supports=True), [3])
        with self.assertRaisesRegex(WorkerError, "supports turned off"):
            audit(base + model + support)
        with self.assertRaisesRegex(WorkerError, "out of sequence"):
            audit(base + model + b";LAYER:-1\n" + support)
        with self.assertRaisesRegex(CuraPlacementError, "raft clears"):
            audit(base.replace(b"Y9", b"Y7.7").replace(b"G1 X8", b"G1 X20", 1) + model)
        with self.assertRaisesRegex(WorkerError, "beneath"):
            audit(model)
        air_gap_support = b";LAYER:-1\n;TYPE:SUPPORT\nG0 X10 Y10 Z.65\nG1 X12 E1\n"
        with self.assertRaisesRegex(WorkerError, "supports turned off"):
            audit(base + air_gap_support + model)
        self.assertEqual(audit(base + air_gap_support + model, supports=True), [3])
        descending = model + model.replace(b";LAYER:0", b";LAYER:1").replace(b"Z.9", b"Z.85")
        with self.assertRaisesRegex(WorkerError, "increasing"):
            audit(base + descending)
        with self.assertRaisesRegex(CuraPlacementError, "height"):
            audit(base + model.replace(b"Z.9", b"Z51"))

    def test_comment_is_not_a_tool_command(self):
        result = self._inspect(
            b"; T1\nG0 X1 Y0\nG1 X2 Y0 E1 ;T1\nM104 T1 S210\n"
        )
        self.assertEqual(result["deposition_moves"], {0: 1})
        self.assertEqual(result["tool_change_counts"], {})

    def test_unsafe_tool_and_gcode_are_rejected(self):
        for data in (b"T16\nG1 X2 Y2 E1\n", b"G1 XNaN Y1 E1\nG1 X5 Y5 E2\n",
                     b"G1 X1 Y1 E1\n;evil\x00\n", b""):
            with self.subTest(data=data), self.assertRaises(WorkerError):
                self._inspect(data)

    def test_symlink_path_is_refused(self):
        original = self.file.with_name("original.gcode")
        original.write_bytes(b"G1 X1 Y1 E1\n")
        self.file.symlink_to(original)
        with self.assertRaises(WorkerError):
            inspect_cura_gcode_tools(self.file)


class CuraPlacedWallAuditTests(unittest.TestCase):
    def test_requires_spatially_correct_walls_with_actual_signed_offsets(self):
        from slicer_worker.cura_toolpath_audit import audit_cura_placed_tool_walls, separated_cura_wall_regions
        import tempfile
        regions = separated_cura_wall_regions([(100, 80, 110, 90), (200, 150, 210, 160)])
        with tempfile.TemporaryDirectory() as temp:
            file = Path(temp) / "output.gcode"
            # T1 carriage is at X=178 before restoring its +22 mm nozzle offset.
            first = "T1\nM83\nG0 X178 Y150\n;TYPE:WALL-OUTER\nG1 X180 E1\nG1 Y154 E1\nG1 X183 E1\n"
            second = "T0\nG0 X100 Y80\n;TYPE:WALL-OUTER\nG1 X102 E1\nG1 Y85 E1\nG1 X105 E1\n"
            file.write_text(first + second)
            self.assertEqual(audit_cura_placed_tool_walls(file, regions, (0, 1), offsets=((0, 0), (22, 0))), [
                {"tool": 0, "outer_wall_moves": 3}, {"tool": 1, "outer_wall_moves": 3},
            ])
            for tools, offsets in (((1, 0), ((0, 0), (22, 0))), ((0, 1), ((0, 0), (0, 0)))):
                with self.assertRaises(WorkerError):
                    audit_cura_placed_tool_walls(file, regions, tools, offsets=offsets)
            file.write_text(first.replace("WALL-OUTER", "SKIRT") + second)
            with self.assertRaises(WorkerError):
                audit_cura_placed_tool_walls(file, regions, (0, 1), offsets=((0, 0), (22, 0)))
        with self.assertRaises(WorkerError):
            separated_cura_wall_regions([(100, 80, 110, 90), (111, 85, 120, 92)])

    def test_repeated_tool_needs_verified_walls_for_each_separate_model(self):
        from slicer_worker.cura_toolpath_audit import audit_cura_placed_tool_walls, separated_cura_wall_regions

        regions = separated_cura_wall_regions([(0, 0, 10, 10), (30, 0, 40, 10), (60, 0, 70, 10)])
        def wall(tool, x):
            return f"T{tool}\nG0 X{x} Y0\n;TYPE:WALL-OUTER\nG1 X{x+1} E1\nG1 Y1 E1\nG1 X{x+2} E1\n"
        with TemporaryDirectory() as temp:
            path = Path(temp) / "output.gcode"
            models = "M83\n" + wall(0, 0) + wall(1, 30)
            path.write_text(models + wall(0, 60))
            self.assertEqual([row["tool"] for row in audit_cura_placed_tool_walls(path, regions, [0, 1, 0])],
                             [0, 1, 0])
            for rejected in (models, models + wall(1, 60)):
                path.write_text(rejected)
                with self.assertRaises(WorkerError):
                    audit_cura_placed_tool_walls(path, regions, [0, 1, 0])
        with self.assertRaises(WorkerError):
            separated_cura_wall_regions([(0, 0, 10, 10), (30, 0, 40, 10), (9, 0, 19, 10)])

    def test_single_assigned_tool_cannot_deposit_on_the_unused_tool(self):
        from slicer_worker.cura_toolpath_audit import audit_cura_placed_tool_walls, separated_cura_wall_regions
        regions = separated_cura_wall_regions([(100, 80, 110, 90)])
        with TemporaryDirectory() as temp:
            path = Path(temp) / "output.gcode"
            valid = "M83\nT1\nG0 X78 Y80\n;TYPE:WALL-OUTER\nG1 X80 E1\nG1 Y85 E1\nG1 X83 E1\n"
            path.write_text(valid)
            self.assertEqual(audit_cura_placed_tool_walls(path, regions, [1], offsets=((0, 0), (22, 0))),
                             [{"tool": 1, "outer_wall_moves": 3}])
            path.write_text(valid + "T0\n;TYPE:SKIRT\nG1 X95 Y95 E1\n")
            with self.assertRaises(WorkerError):
                audit_cura_placed_tool_walls(path, regions, [1], offsets=((0, 0), (22, 0)))

    def test_colour_requires_both_model_walls_not_just_a_tool_change_or_purge(self):
        from slicer_worker.cura_toolpath_audit import audit_cura_colour_walls
        bounds = (100, 80, 120, 100)
        offsets = ((0, 0), (22, 0))
        with TemporaryDirectory() as temp:
            path = Path(temp) / "output.gcode"
            prefix = "M83\nT0\nG0 X100 Y80\n;TYPE:WALL-OUTER\nG1 X103 E1\nG1 Y83 E1\nG1 X105 E1\n"
            native = "T1\nG0 X78 Y80\n;TYPE:WALL-OUTER\nG1 X81 E1\nG1 Y83 E1\nG1 X83 E1\n"
            path.write_text(prefix + native)
            self.assertEqual(audit_cura_colour_walls(path, bounds, offsets=offsets), [3, 3])
            for invalid in (native.replace("WALL-OUTER", "PRIME-TOWER"), native.replace("X78", "X55")):
                path.write_text(prefix + invalid)
                with self.assertRaises(WorkerError):
                    audit_cura_colour_walls(path, bounds, offsets=offsets)

    def test_plain_companion_rejects_even_nonwall_t1_deposition_crossing_its_reserve(self):
        from slicer_worker.cura_toolpath_audit import audit_cura_multi_model_colour_walls

        regions = ((100, 80, 110, 90), (200, 80, 210, 90))
        offsets = ((0, 0), (22, 0))
        def walls(tool, x):
            return (f"T{tool}\nG0 X{x} Y80\n;TYPE:WALL-OUTER\n"
                    f"G1 X{x+2} E1\nG1 Y85 E1\nG1 X{x+5} E1\n")

        with TemporaryDirectory() as temp:
            path = Path(temp) / "output.gcode"
            painted = "M83\n" + walls(0, 100) + walls(1, 78)
            valid = painted + walls(0, 200)
            path.write_text(valid)
            self.assertEqual(audit_cura_multi_model_colour_walls(
                path, regions, offsets=offsets, painted=(True, False)), [[3, 3], [3, 0]])
            # In nozzle coordinates this crosses 190 to 220 past the plain model.
            path.write_text(valid + "T1\nG0 X168 Y85\n;TYPE:FILL\nG1 X198 E1\n")
            with self.assertRaisesRegex(WorkerError, "T1 inside a T0-only model"):
                audit_cura_multi_model_colour_walls(path, regions, offsets=offsets, painted=(True, False))
            path.write_text(painted)
            with self.assertRaisesRegex(WorkerError, "expected tools"):
                audit_cura_multi_model_colour_walls(path, regions, offsets=offsets, painted=(True, False))

    def test_tower_requires_two_tools_and_verified_native_footprint(self):
        from slicer_worker.cura_toolpath_audit import audit_cura_prime_tower

        def tower(tool, x):
            return (f"T{tool}\nG0 X{x} Y100\n;TYPE:PRIME-TOWER\n"
                    f"G1 X{x+19} E1\nG1 Y119 E1\nG1 X{x} E1\n")
        with TemporaryDirectory() as temp:
            path = Path(temp) / "output.gcode"
            source = "M83\n" + tower(0, 150) + tower(1, 128)
            path.write_text(source)
            self.assertEqual(audit_cura_prime_tower(path, (140, 90, 180, 130), offsets=((0, 0), (22, 0))), [3, 3])
            for invalid in (source.replace("PRIME-TOWER", "SKIRT"),
                            "M83\n" + tower(0, 150),
                            "M83\n" + tower(0, 157) + tower(1, 135),
                            "M83\n" + tower(0, 150) + tower(1, 200)):
                path.write_text(invalid)
                with self.assertRaises(WorkerError):
                    audit_cura_prime_tower(path, (140, 90, 180, 130), offsets=((0, 0), (22, 0)))

    def test_tower_rejects_support_crossing_its_reserve_even_with_both_endpoints_outside(self):
        from slicer_worker.cura_placed_plate import CuraTowerPlacementError
        from slicer_worker.cura_toolpath_audit import audit_cura_prime_tower

        with TemporaryDirectory() as temp:
            path = Path(temp) / "output.gcode"
            # Cross the reserved rectangle with a deposited support interface.
            path.write_text("M83\nT0\nG0 X130 Y110\n;TYPE:SUPPORT-INTERFACE\nG1 X190 E1\n")
            with self.assertRaisesRegex(CuraTowerPlacementError, "generated supports"):
                audit_cura_prime_tower(path, (140, 90, 180, 130), offsets=((0, 0), (22, 0)), clear_support=True)
