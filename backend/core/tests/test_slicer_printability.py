from django.test import SimpleTestCase
from core.slicer_printability import audit_generated_printability, MAX_SOURCE


def fixture(model2_x=30, support=False, bridge=False, label="Outer wall"):
    # Synthetic, explicit relative extrusion and native role comments.
    first = "G90\nM83\nG1 Z0.2\n;TYPE:" + label + "\nG0 X0 Y0\nG1 X8 Y0 E1\n"
    if support:
        first += ";TYPE:Support interface\nG0 X30 Y0\nG1 X38 Y0 E1\n"
    first += "G1 Z1.2\n;TYPE:" + label + "\nG0 X0 Y0\nG1 X8 Y0 E1\n"
    first += "G0 X%d Y0\nG1 X%d Y0 E1\n" % (model2_x, model2_x+8)
    if bridge:
        first += ";TYPE:Bridge\nG0 X8 Y0\nG1 X%d Y0 E1\n" % model2_x
    return first.encode()


class PrintabilityTests(SimpleTestCase):
    def test_possible_disconnected_deposition_is_advisory(self):
        for role in ("Outer wall","External perimeter","WALL-OUTER","Skin","Infill"):
            with self.subTest(role=role):
                report=audit_generated_printability(fixture(label=role))
                self.assertEqual(report["status"],"warning")
                self.assertEqual(report["layers_mm"],[1.2])

    def test_anchored_bridge_and_support_interface_do_not_warn(self):
        for raw in (fixture(bridge=True),fixture(support=True),fixture(model2_x=8)):
            with self.subTest(raw=raw):
                self.assertEqual(audit_generated_printability(raw)["status"],"no_warning_detected")

    def test_unsupported_unknown_sampled_or_oversized_are_not_certified(self):
        self.assertEqual(audit_generated_printability(b"x"*(MAX_SOURCE+1))["status"],"not_checked")
        self.assertEqual(audit_generated_printability(fixture(label="Other"))["status"],"not_checked")
        self.assertEqual(audit_generated_printability(b"G1 X1 Y1 E1\x00")["status"],"not_checked")
