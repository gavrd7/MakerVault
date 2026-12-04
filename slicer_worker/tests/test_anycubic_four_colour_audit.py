"""Four-colour native acceptance requires source-local positive XY extrusion."""
from unittest import TestCase

from slicer_worker.anycubic_material_audit import audit_four_colour_painted_cube
from slicer_worker.runner import WorkerError


def fixture(*, missing=None, purge_only=False, relative=False):
    lines = ["G90", "M83" if relative else "M82"]
    for tool in range(4):
        lines.append("T%d" % tool)
        lines.append("G92 E0")
        lines.append("G0 X70 Y105")
        for step in range(16):
            if purge_only or tool == missing:
                # Correct T command and E, but outside source-model geometry.
                lines.append("G1 X%.3f Y185 E%.3f" % (
                    55 + step * .2, .1 if relative else (step+1)*.1))
            else:
                lines.append("G1 X%.3f Y105 E%.3f" % (
                    70 + step * .2, .1 if relative else (step+1)*.1))
    return ("\n".join(lines) + "\n").encode()


class NativeFourColourSourceLocalAuditTests(TestCase):
    def test_real_model_deposition_for_all_four_tools(self):
        for relative in (False, True):
            with self.subTest(relative=relative):
                result = audit_four_colour_painted_cube(fixture(relative=relative))
                self.assertEqual(result["source_cube_positive_xy_moves_by_tool"],
                                 {0: 15, 1: 15, 2: 15, 3: 15})
                self.assertFalse(result["physical_ace_mapping_verified"])
                self.assertFalse(result["facet_boundary_quality_verified"])

    def test_wrong_or_missing_tool_and_purge_only_never_pass(self):
        for missing in range(4):
            with self.subTest(missing=missing), self.assertRaisesRegex(
                    WorkerError, "source-local deposits"):
                audit_four_colour_painted_cube(fixture(missing=missing))
        with self.assertRaisesRegex(WorkerError, "source-local deposits"):
            audit_four_colour_painted_cube(fixture(purge_only=True))

    def test_unexpected_fifth_tool_inside_painted_model_is_rejected(self):
        original = fixture()
        # Every expected tool still deposits, but an unrequested extra
        # material also enters the model. Global T0..T3 counts are not enough.
        extra = (
            b"T4\nG92 E0\nG0 X70 Y105\n"
            + b"".join(
                ("G1 X%.3f Y105 E%.3f\n" % (70+i*.2, (i+1)*.1)).encode()
                for i in range(16))
        )
        with self.assertRaisesRegex(WorkerError, "unexpected model material"):
            audit_four_colour_painted_cube(original + extra)
        # A stray unsupported tool outside the source cube does not
        # masquerade as a fifth colour painted on the model.
        outside = b"T4\nG92 E0\nG0 X150 Y150\nG1 X151 Y150 E1\n"
        proof = audit_four_colour_painted_cube(original + outside)
        self.assertEqual(len(proof["source_cube_positive_xy_moves_by_tool"]), 4)

    def test_comments_invalid_data_and_stationary_moves_fail(self):
        bad = b";T0 G1 X75 Y105 E1\nT0\nG0 X75 Y105\n"
        with self.assertRaises(WorkerError):
            audit_four_colour_painted_cube(bad)
        with self.assertRaisesRegex(WorkerError, "UTF-8"):
            audit_four_colour_painted_cube(b"\xff")
        with self.assertRaises(WorkerError):
            audit_four_colour_painted_cube(b"G1 X1 E1\n", min_moves=0)
        with self.assertRaisesRegex(WorkerError, "coordinates"):
            audit_four_colour_painted_cube(("T0\nG1 X" + "9"*400 + " Y105 E2").encode())
