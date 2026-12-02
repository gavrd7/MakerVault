"""Regression for exact source-local Elegoo manual support acceptance."""
from django.test import SimpleTestCase

from core.slicer_elegoo_support_blocker_audit import _blocked_columns
from core.slicer_elegoo_support_enforcer_audit import audit_elegoo_support_enforcer
from core.slicer_material_gcode_audit import MaterialGcodeAuditError
from scripts.build_snapmaker_semantic_fixture import make


def support_source():
    _archive, source = make(
        "support", preserve_native_placement=True,
        full_facet=True, return_source=True)
    return source


def paths(source, *, wrong_region=False, tower_only=False, no_support=False):
    cells = _blocked_columns(source, 220, 220, slot=0)
    first = next(iter(cells.values()))[0]
    left, right, front, back, ceiling = first
    x = (left + right) / 2
    y = (front + back) / 2
    if wrong_region:
        # The identical left ledge is deliberately not user-painted.
        x -= 30
    if tower_only:
        x = y = 190
    z = max(1, ceiling / 2)
    lines = ["G90", "M83", ";TYPE:Support", f"G0 X{x:.3f} Y{y:.3f} Z{z:.3f}"]
    if not no_support:
        for index in range(30):
            lines.append(f"G1 X{x + (0.3 if index % 2 else -.3):.3f} Y{y:.3f} E0.05")
    lines.extend([";TYPE:Outer wall", "G0 X110 Y110 Z18"])
    for index in range(30):
        lines.append(f"G1 X{110 + (0.3 if index % 2 else -.3):.3f} Y110 E0.05")
    return ("\n".join(lines) + "\n").encode()


class NativeElegooSupportEnforcerTests(SimpleTestCase):
    def test_positive_support_paths_under_painted_underside(self):
        source = support_source()
        proof = audit_elegoo_support_enforcer(
            paths(source), source, bed_width=220, bed_depth=220)
        self.assertGreaterEqual(proof["painted_underside_support_e_moves"], 20)
        self.assertGreaterEqual(proof["source_model_outer_wall_moves"], 20)

    def test_absolute_e_resets_per_tool_on_native_canvas_switch(self):
        source = support_source()
        original = paths(source).decode().splitlines()
        result = ["G90", "M82", "T1"]
        current_e = 0.0
        for line in original[2:]:
            if line == ";TYPE:Outer wall":
                result.append("T0")
                current_e = 0.0
            if line.startswith("G1 ") and line.endswith(" E0.05"):
                current_e += 0.05
                line = line[:-5] + f" E{current_e:.4f}"
            result.append(line)
        proof = audit_elegoo_support_enforcer(
            ("\n".join(result) + "\n").encode(),
            source, bed_width=220, bed_depth=220)
        self.assertGreaterEqual(proof["painted_underside_support_e_moves"], 20)
        self.assertGreaterEqual(proof["source_model_outer_wall_moves"], 20)

    def test_native_carriage_offset_requires_matching_nozzle_coordinates(self):
        import re
        original = paths(support_source()).decode()
        carriage = re.sub(r"Y(-?\\d+(?:\\.\\d+)?)",
                          lambda match: "Y" + str(round(float(match.group(1)) - 1.5, 4)),
                          original).encode()
        proof = audit_elegoo_support_enforcer(
            carriage, support_source(), bed_width=220, bed_depth=220,
            nozzle_xy_offset=(0.0, 1.5))
        self.assertGreaterEqual(proof["painted_underside_support_e_moves"], 20)
        for offset in ((0.0, float("nan")), (0.0, 26.0), (0.0,)):
            with self.subTest(offset=offset), self.assertRaises(MaterialGcodeAuditError):
                audit_elegoo_support_enforcer(
                    carriage, support_source(), bed_width=220, bed_depth=220,
                    nozzle_xy_offset=offset)

    def test_support_elsewhere_or_purge_tower_is_not_accepted(self):
        source = support_source()
        for kwargs in ({"wrong_region": True}, {"tower_only": True},
                       {"no_support": True}):
            with self.subTest(kwargs=kwargs), self.assertRaises(MaterialGcodeAuditError):
                audit_elegoo_support_enforcer(
                    paths(source, **kwargs), source, bed_width=220, bed_depth=220)
