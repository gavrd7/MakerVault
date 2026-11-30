"""CANVAS model-local source extrusion audit must fail closed."""
from django.test import SimpleTestCase

from core.slicer_elegoo_material_audit import audit_elegoo_canvas_plate
from core.slicer_material_gcode_audit import MaterialGcodeAuditError
from scripts.build_slicer_multimodel_fixture import cube_fixture_stl


def fixture(omit_right=False, foreign=False):
    mesh = cube_fixture_stl(20)
    rows = [(
        {"instance_id": "canvas-" + str(i), "x_mm": x, "y_mm": 0,
         "rotation_deg": 0, "scale_percent": 100,
         "rotation_xyz_deg": [0, 0], "scale_xyz_percent": [100, 100, 100]},
        mesh,
    ) for i, x in enumerate((-35, 35))]
    lines = ["G90", "M83", "T0", "G0 X75 Y109 Z1"]
    for i in range(32):
        lines.append("G1 X" + ("76" if i % 2 else "74") + " Y109 E0.04")
    lines.extend(["T1", "G0 X145 Y109 Z1"])
    if not omit_right:
        for i in range(32):
            lines.append("G1 X" + ("146" if i % 2 else "144") + " Y109 E0.04")
    if foreign:
        lines.extend(["G0 X75 Y109 Z1", "G1 X76 Y109 E0.05"])
    return rows, ("\n".join(lines) + "\n").encode("utf-8")


class ElegooCanvasMaterialAuditTests(SimpleTestCase):
    def test_correct_tools_deposit_in_both_source_models(self):
        sources, output = fixture()
        proof = audit_elegoo_canvas_plate(
            output, sources, (0, 1), bed_width=220, bed_depth=220)
        self.assertEqual(proof[0]["model_positive_e_moves_by_tool"][0], 32)
        self.assertEqual(proof[1]["model_positive_e_moves_by_tool"][1], 32)

    def test_tool_change_and_prime_tower_cannot_replace_model_deposition(self):
        sources, output = fixture(omit_right=True)
        with self.assertRaises(MaterialGcodeAuditError):
            audit_elegoo_canvas_plate(
                output, sources, (0, 1), bed_width=220, bed_depth=220)

    def test_cross_model_filament_is_rejected(self):
        sources, output = fixture(foreign=True)
        with self.assertRaises(MaterialGcodeAuditError):
            audit_elegoo_canvas_plate(
                output, sources, (0, 1), bed_width=220, bed_depth=220)

    def test_single_model_painted_tool_requires_real_deposition(self):
        source, output = fixture()
        item, mesh = source[0]
        printer = "00000000-0000-0000-0000-000000000001"
        paint = {"version": 2, "signature": "12:1a",
                 "palette": [{"label": "Blue", "color": "#0000FF",
                              "printer_id": printer, "slot_id": "paint-slot",
                              "slot_index": 1}],
                 "regions": [{"slot": 0, "patches": [{
                     "face": 0,
                     "polygon": [[0., 0., 0.], [1., 0., 0.], [0., 1., 0.]],
                 }]}]}
        painted = ({**item, "colour_paint": paint}, mesh)
        # Two logical materials must deposit within the SAME painted model.
        base_moves = b"".join(
            f"G1 X{74 if i % 2 == 0 else 76} Y109 E0.05\\n".encode()
            for i in range(32))
        paint_moves = b"".join(
            f"G1 X{76 if i % 2 == 0 else 74} Y109 E0.05\\n".encode()
            for i in range(32))
        both = (b"G90\\nM83\\nT0\\nG0 X75 Y109 Z1\\n" + base_moves +
                b"T1\\nG0 X75 Y109 Z1\\n" + paint_moves)
        proof = audit_elegoo_canvas_plate(
            both, [painted], [0], bed_width=220, bed_depth=220,
            tool_bindings={"base-slot": 0, "paint-slot": 1}, printer_id=printer)
        self.assertGreaterEqual(
            proof[0]["model_positive_e_moves_by_tool"][1], 20)
        with self.assertRaises(MaterialGcodeAuditError):
            audit_elegoo_canvas_plate(
                b"G90\\nM83\\nT0\\nG0 X75 Y109 Z1\\n" +
                base_moves,
                [painted], [0], bed_width=220, bed_depth=220,
                tool_bindings={"base-slot": 0, "paint-slot": 1},
                printer_id=printer)

    def test_malformed_tool_assignment_is_rejected(self):
        sources, output = fixture()
        for tools in ((0,), (0, True), (0, -1)):
            with self.subTest(tools=tools), self.assertRaises(MaterialGcodeAuditError):
                audit_elegoo_canvas_plate(
                    output, sources, tools, bed_width=220, bed_depth=220)
