"""Native Elegoo blockers must actually suppress support below painted ledges."""
from django.test import SimpleTestCase

from core.slicer_elegoo_support_blocker_audit import audit_elegoo_support_blocker
from core.slicer_material_gcode_audit import MaterialGcodeAuditError
from scripts.build_snapmaker_semantic_fixture import make


def source():
    _project, original = make(
        "support", preserve_native_placement=True, full_facet=True,
        support_blocker=True, return_source=True)
    return original


def gcode(*, support_below_block=False, with_walls=True):
    rows = ["G90", "M83", "; FEATURE:Outer wall", "G0 X105 Y105 Z5"]
    if with_walls:
        for i in range(32):
            rows.append(f"G1 X{105 + (i % 2)} Y105 E0.04")
    rows.extend(["; FEATURE:Support", "G0 X125 Y110 Z7"])
    for i in range(32):
        rows.append(f"G1 X{125 + (i % 2)} Y110 E0.04")
    if support_below_block:
        rows.extend(["G0 X94 Y110 Z7", "G1 X95 Y110 E0.05"])
    return ("\n".join(rows) + "\n").encode()


class NativeElegooSupportBlockerTests(SimpleTestCase):
    def test_source_local_blocker_keeps_other_supports(self):
        proof = audit_elegoo_support_blocker(
            gcode(), source(), bed_width=220, bed_depth=220)
        self.assertEqual(proof["support_moves_beneath_blocked_source"], 0)
        self.assertGreaterEqual(proof["source_model_outer_wall_moves"], 20)

    def test_extruding_inside_blocked_source_is_rejected(self):
        with self.assertRaises(MaterialGcodeAuditError):
            audit_elegoo_support_blocker(
                gcode(support_below_block=True), source(),
                bed_width=220, bed_depth=220)

    def test_without_real_model_walls_no_suppression_is_not_proof(self):
        with self.assertRaises(MaterialGcodeAuditError):
            audit_elegoo_support_blocker(
                gcode(with_walls=False), source(),
                bed_width=220, bed_depth=220)
