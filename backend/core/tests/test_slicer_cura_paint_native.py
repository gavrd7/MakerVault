"""Opt-in CLI evidence for whole-face paint, never an admission test.

With the exact signed and baseline-qualified 5.14.0 installer store:
  MAKERVAULT_CURA_TEST_STORE=/absolute/cura-versions PYTHONPATH=.:backend \
    python -m core.tests.test_slicer_cura_paint_native

Run these native probes offline. They never create a slice job, enable painting
in the Workbench, or send G-code to a printer.
"""
from collections import Counter
from os import environ
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest

from core.slicer_cura_paint_texture import encode_cura_face_paint
from core.slicer_preview import generated_preview

_VERSION = "5.14.0"
_CUBE_VERTICES = (
    (0, 0, 0), (20, 0, 0), (20, 20, 0), (0, 20, 0),
    (0, 0, 10), (20, 0, 10), (20, 20, 10), (0, 20, 10),
)
_CUBE_FACES = (
    (0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4),
    (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7),
)


def _binary_stl(vertices, faces):
    return (
        b"MakerVault".ljust(80, b"\0") + struct.pack("<I", len(faces))
        + b"".join(
            struct.pack("<12fH", 0, 0, 0, *vertices[a], *vertices[b], *vertices[c], 0)
            for a, b, c in faces
        )
    )


def _cantilever():
    # 6 mm stem supports the left 6 mm of a 20 mm wide cap. Faces 12
    # and 13 exclusively cover the unsupported downward-facing underside.
    xz = ((0, 0), (6, 0), (6, 8), (20, 8), (20, 12), (0, 12))
    vertices = tuple((x, y, z) for y in (0, 20) for x, z in xz)
    front = ((0, 1, 2), (0, 2, 5), (2, 3, 4), (2, 4, 5))
    faces = list(front) + [(c + 6, b + 6, a + 6) for a, b, c in front]
    for i in range(6):
        j = (i + 1) % 6
        faces.extend(((j, i, i + 6), (j, i + 6, j + 6)))
    return _binary_stl(vertices, faces)


@unittest.skipUnless(environ.get("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
class CuraNativePaintTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from slicer_worker.cura_version_store import read_qualified_cura_version

        cls.root, _ = read_qualified_cura_version(
            Path(environ["MAKERVAULT_CURA_TEST_STORE"]), _VERSION,
        )

    def slice_preview(self, stl, *, modes=None, s5=True, supports=False):
        from slicer_worker.cura_acceptance import run_staged_acceptance
        from slicer_worker.cura_profile_binding import bind_signed_cura_profiles

        if s5:
            machine = "ultimaker_s5"
            tools, layer = 2, 0.1
            quality = "quality/ultimaker_s5/um_s5_global_Normal_Quality.inst.cfg"
            materials = {i: "materials/generic_pla.xml.fdm_material" for i in range(tools)}
        else:
            machine = "creality_ender3"
            tools, layer = 1, 0.12
            quality = "quality/creality/base/base_global_super.inst.cfg"
            materials = {0: "materials/eryone_pla.xml.fdm_material"}
        binding = bind_signed_cura_profiles(
            self.root, _VERSION, machine, tools, quality_path=quality, material_paths=materials,
        )
        with TemporaryDirectory(prefix="cura-native-face-paint-") as directory:
            work = Path(directory)
            (work / "input.stl").write_bytes(stl)
            if modes:
                paint = encode_cura_face_paint(stl, tool_count=tools, base_tool=0, by_mode=modes)
                (work / "input.uv").write_bytes(paint.uv)
                (work / "input.png").write_bytes(paint.png)
            result = run_staged_acceptance(
                self.root, work, machine_id=machine, layer_height=layer, extruder_count=tools,
                adhesion="none", supports=supports, prime_tower=False, _profile_binding=binding,
            )
            self.assertTrue(result["candidate_only"])
            preview = generated_preview((work / "output.gcode").read_text())
            self.assertFalse(preview["sampled"])
            return preview

    def test_tool_one_deposits_on_the_requested_face_not_opposite_face(self):
        stl = _binary_stl(_CUBE_VERTICES, _CUBE_FACES)
        control = self.slice_preview(stl)
        self.assertFalse(any(row[7] == 1 for row in control["segments"]))
        for faces, expected in (((6, 7), (180, 186)), ((10, 11), (164, 170))):
            with self.subTest(faces=faces):
                painted = self.slice_preview(stl, modes={"extruder": {index: 1 for index in faces}})
                # Cura reports carriage offsets: restore the signed 22 mm
                # T1 nozzle offset before comparing model X positions.
                walls = [r for r in painted["segments"] if r[5] == "WALL-OUTER" and r[7] == 1]
                self.assertGreater(len(walls), 50)
                self.assertTrue(all(expected[0] <= x + 22 <= expected[1] for r in walls for x in (r[0], r[2])))

    def test_painted_support_is_enforced_and_blocked_in_the_overhang(self):
        stl = _cantilever()
        for painted, enabled, expect in ((None, False, False), (1, False, True),
                                         (None, True, True), (2, True, False)):
            with self.subTest(painted=painted, enabled=enabled):
                modes = {"support": {12: painted, 13: painted}} if painted is not None else None
                preview = self.slice_preview(stl, s5=False, supports=enabled, modes=modes)
                support = [r for r in preview["segments"] if r[5] == "SUPPORT"]
                self.assertEqual(bool(support), expect)
                self.assertGreater(preview["feature_counts"]["WALL-OUTER"], 100)
                if support:
                    self.assertGreater(len(support), 100)
                    self.assertTrue(all(123 <= x <= 139 for r in support for x in (r[0], r[2])))

    def test_seam_preferences_and_blockers_change_outer_wall_start_positions(self):
        stl = _binary_stl(_CUBE_VERTICES, _CUBE_FACES)
        for modes, expected_x in (
                (None, 184.8), ({"seam": {4: 1, 5: 1, 10: 1, 11: 1}}, 165.2),
                ({"seam": {8: 2, 9: 2}}, 165.2)):
            with self.subTest(modes=modes):
                preview = self.slice_preview(stl, modes=modes)
                starts = {}
                for row in preview["segments"]:
                    if row[5] == "WALL-OUTER":
                        starts.setdefault(row[4], row[0])
                self.assertGreater(len(starts), 80)
                count = Counter(round(x, 1) for x in starts.values())
                self.assertGreater(count[expected_x], len(starts) * 0.9)


if __name__ == "__main__":
    from slicer_worker.combined_service import block_worker_outbound_connections

    block_worker_outbound_connections()
    unittest.main()
