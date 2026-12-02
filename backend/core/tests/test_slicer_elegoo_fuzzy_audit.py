"""Native fuzzy audit must recognize region-local texture, not generic short moves."""
from django.test import SimpleTestCase

from core.slicer_elegoo_fuzzy_audit import audit_elegoo_fuzzy_region
from core.slicer_material_gcode_audit import MaterialGcodeAuditError
from core.slicer_plate_3mf import _triangles
from core.slicer_native_support_paint import _fingerprint
from scripts.build_slicer_multimodel_fixture import cube_fixture_stl


def source():
    raw = cube_fixture_stl(20)
    tri = list(_triangles(raw))
    x0 = [min(p[k] for face in tri for p in face) for k in range(3)]
    x1 = [max(p[k] for face in tri for p in face) for k in range(3)]
    origin = ((x0[0] + x1[0]) / 2, (x0[1] + x1[1]) / 2, x0[2])
    local = [[tuple(p[k] - origin[k] for k in range(3)) for p in face]
             for face in tri]
    item = {"instance_id": "elegoo-fuzzy-test", "x_mm": 0, "y_mm": 0,
            "z_mm": 0, "rotation_deg": 0, "scale_percent": 100,
            "rotation_xyz_deg": [0, 0], "scale_xyz_percent": [100, 100, 100],
            "fuzzy_skin_paint": {
                "version": 2, "signature": _fingerprint(local),
                "regions": [{"slot": 0, "patches": [
                    {"face": face, "polygon": [list(p) for p in local[face]]}
                    for face in (4, 5)
                ]}],
            }}
    return item, raw


def gcode(*, short_painted=True, short_smooth=False):
    lines = ["G90", "M83", "; FEATURE:Outer wall",
             "G0 X104 Y100 Z10"]
    for i in range(100):
        x = (104.2 if i % 2 == 0 else 104)
        if not short_painted:
            x = 115 if i % 2 == 0 else 104
        lines.append(f"G1 X{x} Y100 E0.05")
    lines.append("G0 X104 Y120 Z10")
    for i in range(50):
        x = (104.2 if i % 2 == 0 else 104) if short_smooth else (
            115 if i % 2 == 0 else 104)
        lines.append(f"G1 X{x} Y120 E0.05")
    return ("\n".join(lines) + "\n").encode()


class ElegooFuzzySourceAuditTests(SimpleTestCase):
    def test_native_short_outer_walls_are_in_painted_patch(self):
        proof = audit_elegoo_fuzzy_region(
            gcode(), source(), bed_width=220, bed_depth=220)
        self.assertGreaterEqual(proof["painted_short_outer_e"], 80)
        self.assertGreaterEqual(proof["unpainted_long_outer_e"], 20)

    def test_cc2_carriage_offset_does_not_hide_painted_front_wall(self):
        carriage = gcode().replace(b"Y100", b"Y98.5").replace(b"Y120", b"Y118.5")
        with self.assertRaises(MaterialGcodeAuditError):
            audit_elegoo_fuzzy_region(carriage, source(), bed_width=220, bed_depth=220)
        proof = audit_elegoo_fuzzy_region(
            carriage, source(), bed_width=220, bed_depth=220,
            nozzle_xy_offset=(0.0, 1.5))
        self.assertTrue(proof["localized_effect_verified"])

    def test_uniformly_scaled_native_source_uses_scaled_paint_bounds(self):
        import re
        item, mesh = source()
        item = {**item, "scale_percent": 120,
                "scale_xyz_percent": [120, 120, 120]}
        original = gcode().decode()
        scaled = re.sub(r"([XY])(-?\\d+(?:\\.\\d+)?)",
                        lambda m: m.group(1) + str(round(
                            110 + (float(m.group(2)) - 110) * 1.2, 4)),
                        original).encode()
        result = audit_elegoo_fuzzy_region(
            scaled, (item, mesh), bed_width=220, bed_depth=220)
        self.assertTrue(result["localized_effect_verified"])

    def test_no_texture_on_painted_face_is_not_accepted(self):
        with self.assertRaises(MaterialGcodeAuditError):
            audit_elegoo_fuzzy_region(
                gcode(short_painted=False), source(),
                bed_width=220, bed_depth=220)

    def test_global_fuzziness_outside_mask_is_not_selective_texture(self):
        with self.assertRaises(MaterialGcodeAuditError):
            audit_elegoo_fuzzy_region(
                gcode(short_smooth=True), source(),
                bed_width=220, bed_depth=220)
