"""Cura brush model preparation preserves geometry and independent masks."""
from io import BytesIO
import struct
from unittest import TestCase
from unittest.mock import patch

from PIL import Image

from core.slicer_cura_brush_regions import prepare_cura_brush_model
from core.slicer_cura_paint_texture import inspect_cura_paint_texture
from core.slicer_mesh import inspect_stl
from core.slicer_native_support_paint import _area, _fingerprint
from core.slicer_plate_3mf import _triangles


def _stl(triangles):
    return (
        b"MakerVault".ljust(80, b"\0") + struct.pack("<I", len(triangles))
        + b"".join(
            struct.pack("<12fH", 0, 0, 0, *(n for point in tri for n in point), 0)
            for tri in triangles
        )
    )


class CuraBrushRegionsTests(TestCase):
    def setUp(self):
        self.triangles = [
            [(0., 0., 0.), (4., 0., 0.), (0., 4., 0.)],
            [(0., 0., 1.), (4., 0., 1.), (0., 4., 1.)],
        ]
        local = [[(x - 2, y - 2, z) for x, y, z in tri] for tri in self.triangles]
        self.signature = _fingerprint(local)
        self.source = _stl(self.triangles)
        self.placement = {"x_mm": 8, "y_mm": -7, "rotation_deg": 90, "scale_percent": 200}

    def paint(self, *, slot=0):
        return {"version": 2, "signature": self.signature, "regions": [{"slot": slot, "patches": [
            {"face": 0, "polygon": [[-2., -2., 0.], [0., -2., 0.], [-2., 0., 0.]]},
        ]}]}

    def prepare(self, **annotations):
        return prepare_cura_brush_model(
            {**self.placement, **annotations}, self.source,
            bed_width=220, bed_depth=220, tool_count=2, base_tool=0, colour_tool_indices={0: 1},
        )

    def test_partial_brush_area_and_transform_survive_all_three_channels(self):
        colour = {**self.paint(), "palette": [{"color": "#ff4500", "label": "T1"}]}
        result = self.prepare(colour_paint=colour, support_paint=self.paint(), seam_paint=self.paint(slot=1))
        self.assertEqual(result.used_tools, frozenset({0, 1}))
        self.assertEqual(inspect_cura_paint_texture(result.png).present_modes, ("extruder", "seam", "support"))
        self.assertEqual(inspect_stl(result.stl)["bounds_mm"], {"min": [114, 99, 0], "max": [122, 107, 2]})
        triangles = list(_triangles(result.stl))
        self.assertGreater(len(triangles), 2)
        self.assertEqual(struct.unpack_from("<I", result.uv)[0], 3 * len(triangles))
        atlas_uv = list(struct.iter_unpack("<6f", result.uv[4:]))
        self.assertEqual(len(atlas_uv), len(triangles))
        painted_area = 0
        total_area = 0
        with Image.open(BytesIO(result.png)) as image:
            for tri, uv in zip(triangles, atlas_uv):
                word = int.from_bytes(bytes(image.getpixel((
                    int(sum(uv[::2]) / 3 * image.width), int(sum(uv[1::2]) / 3 * image.height),
                ))), "big")
                area = _area(tri, (0, 0, 1))
                total_area += area
                if word:
                    self.assertEqual((word & 31, (word >> 5) & 3, (word >> 7) & 3), (1, 1, 2))
                    self.assertTrue(all(118 <= x <= 122 and 99 <= y <= 103 and z == 0 for x, y, z in tri))
                    painted_area += area
        self.assertAlmostEqual(total_area, 64)
        self.assertAlmostEqual(painted_area, 8)

    def test_support_strokes_with_the_same_instruction_cover_their_union(self):
        paint = self.paint()
        patches = paint["regions"][0]["patches"]
        patches.append({"face": 0, "polygon": [[-1., -2., 0.], [1., -2., 0.], [-1., 0., 0.]]})
        result = self.prepare(support_paint=paint)
        triangles = list(_triangles(result.stl))
        uv = struct.iter_unpack("<6f", result.uv[4:])
        with Image.open(BytesIO(result.png)) as image:
            painted = sum(
                _area(face, (0, 0, 1))
                for face, xy in zip(triangles, uv, strict=True)
                if image.getpixel((int(sum(xy[::2]) / 3 * image.width),
                                   int(sum(xy[1::2]) / 3 * image.height)))[2] == 32
            )
        self.assertAlmostEqual(painted, 14)  # Union 3.5 mm², then 200% linear scale.
        self.assertAlmostEqual(sum(_area(face, (0, 0, 1)) for face in triangles), 64)

        paint["regions"].append({"slot": 1, "patches": [patches.pop()]})
        with self.assertRaisesRegex(ValueError, "Overlapping support"):
            self.prepare(support_paint=paint)

    def test_large_ascii_source_keeps_the_same_bounded_mesh_and_sidecars(self):
        binary = self.prepare(support_paint=self.paint())
        # STL allows extra whitespace. Growing only the source representation
        # must not change the fingerprint, baked mesh or native paint mask.
        lines = ["solid test"]
        for face in self.triangles:
            lines += ["facet normal 0 0 0", "outer loop"]
            lines += [f"vertex {x} {y} {z}" for x, y, z in face]
            lines += ["endloop", "endfacet"]
        lines += ["endsolid test"]
        source = lines[0].encode() + b"\n" + (b" " * 2048 + b"\n") * 4600 + "\n".join(lines[1:]).encode()
        self.assertGreater(len(source), 8 * 1024 * 1024)
        self.source = source
        self.assertEqual(self.prepare(support_paint=self.paint()), binary)

    def test_empty_facet_is_omitted_without_reindexing_saved_paint(self):
        baseline = self.prepare(support_paint=self.paint())
        empty = [(0., 0., 0.), (1., 1., 0.), (2., 2., 0.)]
        original = [empty, *self.triangles]
        self.source = _stl(original)
        paint = self.paint()
        with self.assertRaisesRegex(ValueError, "fingerprint"):
            self.prepare(support_paint=paint)
        paint["signature"] = _fingerprint([[(x - 2, y - 2, z) for x, y, z in face] for face in original])
        paint["regions"][0]["patches"][0]["face"] = 1
        self.assertEqual(self.prepare(support_paint=paint), baseline)
        paint["regions"][0]["patches"][0]["face"] = 0
        with self.assertRaisesRegex(ValueError, "Paint refers to a zero-area STL triangle"):
            self.prepare(support_paint=paint)

    def test_empty_facet_that_moves_the_bounds_is_not_repaired(self):
        self.source = _stl([[(8., 8., 0.)] * 3, *self.triangles])
        with self.assertRaisesRegex(ValueError, "Empty STL facets change the model bounds"):
            self.prepare(support_paint=self.paint())

    def test_dense_binary_source_is_rejected_before_scanning_faces(self):
        count = 500_001
        self.source = b"MakerVault".ljust(80, b"\0") + struct.pack("<I", count) + bytes(50 * count)
        with patch("core.slicer_cura_brush_regions.inspect_stl") as inspect, \
                patch("core.slicer_cura_brush_regions.plate_triangle_budget", return_value=500_000):
            with self.assertRaisesRegex(ValueError, "500,000 STL triangles; this model has 500,001"):
                self.prepare(support_paint=self.paint())
            inspect.assert_not_called()

    def test_stale_and_outside_patches_fail_closed(self):
        with self.assertRaisesRegex(ValueError, "fingerprint"):
            self.prepare(support_paint={**self.paint(), "signature": "2:1111"})
        outside = self.paint()
        outside["regions"][0]["patches"][0]["polygon"][0][2] = 0.25
        with self.assertRaisesRegex(ValueError, "coplanar"):
            self.prepare(seam_paint=outside)

    def test_repeated_identical_support_does_not_add_geometry(self):
        single = self.prepare(support_paint=self.paint())
        repeated = self.paint()
        repeated["regions"][0]["patches"] *= 65
        self.assertEqual(self.prepare(support_paint=repeated), single)

    def test_many_small_disjoint_regions_on_one_face_preserve_paint(self):
        paint = self.paint()
        paint["regions"][0]["patches"] = [
            {"face": 0, "polygon": [[x, y, 0], [x + .05, y, 0], [x, y + .05, 0]]}
            for i in range(16) for j in range(24)
            for x, y in [(-1.95 + .07 * i, -1.95 + .07 * j)]
        ]
        result = self.prepare(support_paint=paint)
        self.assertEqual(inspect_cura_paint_texture(result.png).present_modes, ("support",))
        triangles = list(_triangles(result.stl))
        with Image.open(BytesIO(result.png)) as image:
            covered = sum(
                _area(tri, (0, 0, 1)) for tri, uv in zip(triangles, struct.iter_unpack("<6f", result.uv[4:]))
                if image.getpixel((int(sum(uv[::2]) / 3 * image.width),
                                   int(sum(uv[1::2]) / 3 * image.height)))[2] & 32
            )
        self.assertAlmostEqual(covered, 384 * .05 * .05 / 2 * 4, delta=1e-5)
        with patch("core.slicer_cura_brush_regions._MAX_CLIP_VERTEX_PASSES", 100):
            with self.assertRaisesRegex(ValueError, "exceeds the clipping work limit"):
                self.prepare(support_paint=paint)

    def test_unsupported_fields_cannot_disappear(self):
        with self.assertRaisesRegex(ValueError, "fuzzy"):
            self.prepare(support_paint=self.paint(), fuzzy_skin_paint=self.paint())
        with self.assertRaisesRegex(ValueError, "expanded"):
            self.prepare(paint_asset_id="not-a-resolved-reference")
        with self.assertRaisesRegex(ValueError, "version-two"):
            self.prepare(colour_paint={"version": 1, "faces": {"0": 0}})
        with self.assertRaisesRegex(ValueError, "cannot be discarded"):
            self.prepare(support_paint=self.paint(), process_overrides={"not_supported": 1})


def _run_signed_brush_probe(store):
    from pathlib import Path
    from tempfile import TemporaryDirectory

    from core.slicer_preview import generated_preview
    from core.tests.test_slicer_cura_paint_native import _CUBE_FACES, _CUBE_VERTICES, _binary_stl
    from slicer_worker.cura_acceptance import run_staged_acceptance
    from slicer_worker.cura_placed_plate import native_placed_stl, signed_cura_plate
    from slicer_worker.cura_profile_binding import bind_signed_cura_profiles
    from slicer_worker.cura_version_store import read_qualified_cura_version

    version, machine = "5.14.0", "ultimaker_s5"
    root, report = read_qualified_cura_version(Path(store), version)
    bed = signed_cura_plate(root, version, machine, receipt=report["source_receipt_sha256"])
    source = _binary_stl(_CUBE_VERTICES, _CUBE_FACES)
    local = [[(x - 10, y - 10, z) for x, y, z in (_CUBE_VERTICES[i] for i in face)] for face in _CUBE_FACES]
    binding = bind_signed_cura_profiles(
        root, version, machine, 2,
        quality_path="quality/ultimaker_s5/um_s5_global_Normal_Quality.inst.cfg",
        material_paths={i: "materials/generic_pla.xml.fdm_material" for i in range(2)},
    )
    cases = (
        ([[10, -10, 0], [10, 0, 0], [10, 0, 5]],
         [[10, -10, 0], [10, 0, 5], [10, 0, 10], [10, -10, 10]], (119, 130)),
        ([[10, 0, 0], [10, 10, 0], [10, 10, 10], [10, 0, 5]],
         [[10, 0, 5], [10, 10, 10], [10, 0, 10]], (130, 141)),
    )
    for lower_triangle, upper_triangle, y_bounds in cases:
        brush = {
            "version": 2, "signature": _fingerprint(local),
            "palette": [{"color": "#ff0000", "label": "T1"}],
            "regions": [{"slot": 0, "patches": [
                {"face": 6, "polygon": lower_triangle},
                {"face": 7, "polygon": upper_triangle},
            ]}],
        }
        item = {"x_mm": 10, "y_mm": 10, "scale_percent": 100, "rotation_deg": 0, "colour_paint": brush}
        painted = prepare_cura_brush_model(
            item, source, bed_width=bed.width, bed_depth=bed.depth,
            tool_count=2, base_tool=0, colour_tool_indices={0: 1},
        )
        native, faces = native_placed_stl(bed, painted.stl)
        if faces <= len(_CUBE_FACES):
            raise AssertionError("The native brush fixture did not split the intended source facets.")
        with TemporaryDirectory(prefix="cura-native-brush-") as temp:
            scratch = Path(temp)
            (scratch / "input.stl").write_bytes(native)
            (scratch / "input.uv").write_bytes(painted.uv)
            (scratch / "input.png").write_bytes(painted.png)
            run_staged_acceptance(
                root, scratch, machine_id=machine, layer_height=0.1, extruder_count=2,
                adhesion="none", supports=False, prime_tower=False,
                _profile_binding=binding, _preserve_placement=True,
            )
            preview = generated_preview((scratch / "output.gcode").read_text())
            walls = [r for r in preview["segments"] if r[5] == "WALL-OUTER"]
            t1 = [r for r in walls if r[7] == 1]
            # Compare model coordinates after undoing the signed S5 carriage offset.
            xs = [r[i] + bed.tool_offsets[1][0] for r in t1 for i in (0, 2)]
            ys = [r[i] + bed.tool_offsets[1][1] for r in t1 for i in (1, 3)]
            if (preview["sampled"] or len(t1) < 100 or not any(r[7] == 0 for r in walls)
                    or not all(180 <= x <= 186 for x in xs)
                    or not all(y_bounds[0] <= y <= y_bounds[1] for y in ys)):
                raise AssertionError("Signed Cura routed paint outside the chosen half of the translated face.")


if __name__ == "__main__":
    # Same signed-store variable as the opt-in whole-face native suite.
    from os import environ
    from slicer_worker.combined_service import block_worker_outbound_connections

    block_worker_outbound_connections()
    _run_signed_brush_probe(environ["MAKERVAULT_CURA_TEST_STORE"])
    print("Signed Cura S5 routed T1 into each chosen brush half-face.")
