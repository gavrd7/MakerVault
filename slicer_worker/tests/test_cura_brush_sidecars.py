"""The unprivileged Cura worker accepts only the canonical brush atlas."""
import struct
import unittest
import zlib

from slicer_worker.cura_brush_sidecars import validate_cura_brush_pair, validate_manual_support_atlas, validate_support_cutter
from slicer_worker.runner import WorkerError


def _chunk(tag, data):
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))


def _png(*, mapping=b'{"seam":[7,8]}', width=4, extra=b'', pixels=None):
    identity = struct.pack(">2I5B", width, 4, 8, 2, 0, 0, 0)
    if pixels is None:
        pixels = (b"\0" + b"\0\0\x80"*width)*4
    return b"".join((b"\x89PNG\r\n\x1a\n", _chunk(b"IHDR", identity),
                     _chunk(b"tEXt", b"Description\0" + mapping), extra,
                     _chunk(b"IDAT", zlib.compress(pixels)), _chunk(b"IEND", b"")))


class CuraBrushSidecarTests(unittest.TestCase):
    raw = bytes(80) + struct.pack("<I", 1) + bytes(50)
    uv = struct.pack("<I6f", 3, .25, .25, .75, .25, .25, .75)

    def test_validates_exact_dimensions_and_single_mode(self):
        self.assertEqual(validate_cura_brush_pair(self.raw, self.uv, _png()), "seam")
        self.assertEqual(validate_cura_brush_pair(self.raw, self.uv, _png(mapping=b'{"support":[5,6]}')), "support")

    def test_manual_support_controls_require_canonical_enforcers(self):
        for value in (0, 32, 64):
            with self.subTest(value=value):
                atlas = _png(mapping=b'{"support":[5,6]}', pixels=(b"\0" + bytes((0, 0, value)) * 4) * 4)
                if value == 32:
                    validate_manual_support_atlas(self.raw, self.uv, atlas)
                else:
                    with self.assertRaisesRegex(ValueError, "manual support enforcers without blockers"):
                        validate_manual_support_atlas(self.raw, self.uv, atlas)
        with self.assertRaisesRegex(ValueError, "manual support enforcers without blockers"):
            validate_manual_support_atlas(self.raw, self.uv, _png())

    def test_qualified_cutter_atlas_cannot_cross_polarity_scopes(self):
        # The stand-alone worker intentionally has no Pillow or Django. Use
        # canonical binary STL, UV and PNG bytes, not the app's atlas encoder.
        def binary_stl(triangles):
            return bytes(80) + struct.pack("<I", len(triangles)) + b"".join(
                struct.pack("<12fH", 0, 0, 0, *(value for point in face for value in point), 0)
                for face in triangles
            )

        model = binary_stl([((0, 0, 0), (1, 0, 0), (0, 1, 0))])
        corners = ((10, 0, 0), (11, 0, 0), (11, 1, 0), (10, 1, 0),
                   (10, 0, 1), (11, 0, 1), (11, 1, 1), (10, 1, 1))
        faces = ((0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7),
                 (0, 1, 5), (0, 5, 4), (1, 2, 6), (1, 6, 5),
                 (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7))
        cutter = binary_stl([tuple(corners[i] for i in face) for face in faces])
        for value, matching, mismatched in ((32, "auto_enforcer", "auto_blocker"),
                                            (64, "auto_blocker", "auto_enforcer")):
            with self.subTest(value=value):
                atlas = _png(mapping=b'{"support":[5,6]}', pixels=(b"\0" + bytes((0, 0, value)) * 4) * 4)
                pair = (model, self.uv, atlas, cutter)
                self.assertEqual(validate_support_cutter(*pair, automatic=True, expected_mode=matching), matching)
                with self.assertRaisesRegex(ValueError, "does not match the saved cutter scope"):
                    validate_support_cutter(*pair, automatic=True, expected_mode=mismatched)

    def test_colour_restricts_filtered_atlas_to_t0_and_t1(self):
        header = b'{"extruder":[0,4]}'
        # Sub filter: the first value is T1 and the later encoded zeros reuse it.
        rows = (b"\1\0\0\1" + b"\0"*9)*4
        self.assertEqual(validate_cura_brush_pair(self.raw, self.uv, _png(mapping=header, pixels=rows),
                                                  colour=True), "extruder")
        for invalid in (b"\0"*52, (b"\0" + b"\0\0\2"*4)*4, (b"\0" + b"\1\0\1"*4)*4):
            with self.assertRaises(WorkerError):
                validate_cura_brush_pair(self.raw, self.uv, _png(mapping=header, pixels=invalid), colour=True)
        with self.assertRaises(WorkerError):
            validate_cura_brush_pair(self.raw, self.uv, _png(), colour=True)

    def test_combined_channels_require_valid_seam_and_support_values(self):
        mapping = b'{"seam":[7,8],"support":[5,6]}'
        # Sub-filtered RGB: seam blocker (bit 8), support enforcer (bit 5).
        rows = (b"\1\0\1\x20" + b"\0" * 9) * 4
        self.assertEqual(validate_cura_brush_pair(self.raw, self.uv, _png(mapping=mapping, pixels=rows)),
                         "seam+support")
        for texel in (b"\0\0\x80", b"\0\0\x20", b"\0\1\x60", b"\0\1\xA0", b"\0\1\x21"):
            with self.subTest(texel=texel), self.assertRaises(WorkerError):
                validate_cura_brush_pair(self.raw, self.uv,
                                         _png(mapping=mapping, pixels=(b"\0" + texel * 4) * 4))

    def test_colour_support_accepts_only_two_tools_and_painted_support(self):
        mapping = b'{"extruder":[0,4],"support":[5,6]}'
        def atlas(value):
            return _png(mapping=mapping, pixels=(b"\0" + bytes((0, 0, value)) * 4) * 4)
        self.assertEqual(validate_cura_brush_pair(self.raw, self.uv, atlas(0x41), colour=True),
                         "extruder+support")
        for value in (0x42, 0x61, 0x01, 0x40, 0x81):
            with self.assertRaises(WorkerError):
                validate_cura_brush_pair(self.raw, self.uv, atlas(value), colour=True)
        with self.assertRaises(WorkerError):
            validate_cura_brush_pair(self.raw, self.uv, atlas(0x41))

    def test_dual_plate_support_companion_is_separately_qualified_and_t0_only(self):
        mapping = b'{"support":[5,6]}'
        def atlas(value):
            return _png(mapping=mapping, pixels=(b"\0" + bytes((0, 0, value)) * 4) * 4)
        for value in (0x20, 0x40):
            self.assertEqual(validate_cura_brush_pair(self.raw, self.uv, atlas(value), colour=True,
                                                      allow_support_companion=True), "support")
        with self.assertRaises(WorkerError):
            validate_cura_brush_pair(self.raw, self.uv, atlas(0x20), colour=True)
        for value in (0, 0x21, 0x41, 0x60, 0xA0):
            with self.subTest(value=value), self.assertRaises(WorkerError):
                validate_cura_brush_pair(self.raw, self.uv, atlas(value), colour=True,
                                         allow_support_companion=True)

    def test_rejects_hidden_chunks_excess_expansion_and_invalid_channels(self):
        for png in (_png(width=4096), _png(extra=_chunk(b"eXIf", b"private")),
                    _png(pixels=bytes(1_000_000)), _png(mapping=b'{"extruder":[0,4]}'),
                    _png(mapping=b'{"seam":[7,8],"support":[5,6]}'), _png()[:-3]):
            with self.subTest(png_len=len(png)), self.assertRaises(WorkerError):
                validate_cura_brush_pair(self.raw, self.uv, png)

    def test_rejects_changed_uv_count_or_corners(self):
        for uv in (self.uv[:-1], struct.pack("<I", 4) + self.uv[4:],
                   struct.pack("<I6f", 3, float("nan"), .25, .75, .25, .25, .75)):
            with self.subTest(uv=uv), self.assertRaises(WorkerError):
                validate_cura_brush_pair(self.raw, uv, _png())
