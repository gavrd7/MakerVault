"""Inspect Cura 5.14 native packed paint PNG without accepting arbitrary metadata."""
from io import BytesIO
import json
import struct
import zlib
from unittest import TestCase

from PIL import Image, PngImagePlugin

from core.slicer_cura_paint_texture import (
    CuraPaintError, encode_cura_face_paint, inspect_cura_paint_texture,
)


def native_texture(mapping, size=(16, 16)):
    output = BytesIO()
    info = PngImagePlugin.PngInfo()
    info.add_text("Description", json.dumps(mapping))
    Image.new("RGBA", size, (0, 0, 0, 0)).save(
        output, format="PNG", pnginfo=info,
    )
    return output.getvalue()


class CuraPaintTextureTests(TestCase):
    def test_three_native_paint_channels(self):
        texture = native_texture({
            "extruder": [0, 4],
            "support": [5, 6],
            "seam": [7, 8],
        })
        preview = inspect_cura_paint_texture(texture)
        self.assertEqual((preview.width, preview.height), (16, 16))
        self.assertEqual(preview.mapping["extruder"], (0, 4))
        self.assertEqual(preview.present_modes, ("extruder", "seam", "support"))

    def test_overlapping_or_out_of_range_bit_intervals_rejected(self):
        for mapping in (
            {"extruder": [0, 4], "support": [4, 6]},
            {"support": [-1, 1]},
            {"extruder": [0, 31]},
            {"support": [0, 32]},
            {"seam": [3, 2]},
            {"support": [True, 2]},
            {"unknown": [0, 1]},
        ):
            with self.subTest(mapping=mapping), self.assertRaises(CuraPaintError):
                inspect_cura_paint_texture(native_texture(mapping))

    def test_missing_description_and_corrupted_png_rejected(self):
        output = BytesIO()
        Image.new("RGB", (4, 4)).save(output, format="PNG")
        for data in (output.getvalue(), b"not a PNG", b""):
            with self.subTest(size=len(data)), self.assertRaises(CuraPaintError):
                inspect_cura_paint_texture(data)

    def test_texture_pixel_and_byte_limits(self):
        # Edit PNG header dimensions/CRC, avoiding allocation of a huge bitmap.
        oversized = bytearray(native_texture({"support": [0, 1]}))
        oversized[16:24] = struct.pack(">II", 4097, 4097)
        oversized[29:33] = struct.pack(">I", zlib.crc32(oversized[12:29]))
        with self.assertRaises(CuraPaintError):
            inspect_cura_paint_texture(bytes(oversized))
        with self.assertRaises(CuraPaintError):
            inspect_cura_paint_texture(b"a" * (8 * 1024 * 1024 + 1))

    def test_face_atlas_matches_binary_stl_corner_order_and_native_channels(self):
        stl = b"MakerVault".ljust(80, b"\x00") + struct.pack("<I", 5) + b"\x00" * 250
        sidecars = encode_cura_face_paint(stl, tool_count=3, base_tool=2, by_mode={
            "extruder": {0: 1}, "support": {0: 1, 4: 2}, "seam": {0: 2, 3: 1},
        })
        self.assertEqual(sidecars, encode_cura_face_paint(
            stl, tool_count=3, base_tool=2,
            by_mode={"seam": {3: 1, 0: 2}, "support": {4: 2, 0: 1}, "extruder": {0: 1}},
        ))
        self.assertEqual(struct.unpack_from("<I", sidecars.uv)[0], 15)
        self.assertEqual(len(sidecars.uv), 4 + 15 * 8)
        preview = inspect_cura_paint_texture(sidecars.png)
        self.assertEqual(preview.mapping, {"extruder": (0, 4), "support": (5, 6), "seam": (7, 8)})
        with Image.open(BytesIO(sidecars.png)) as image:
            self.assertEqual(image.mode, "RGB")
            expected = [(1, 1, 2), (2, 0, 0), (2, 0, 0), (2, 0, 1), (2, 2, 0)]
            uv = list(struct.iter_unpack("<2f", sidecars.uv[4:]))
            for face, modes in enumerate(expected):
                corners = uv[3 * face:3 * face + 3]
                self.assertEqual(len(set(corners)), 3)
                # Sample all three corners and their interpolated centre in
                # CuraEngine's native pixel and channel byte order.
                centre = tuple(sum(p[i] for p in corners) / 3 for i in range(2))
                for u, v in (*corners, centre):
                    rgb = image.getpixel((int(u * image.width), int(v * image.height)))
                    word = int.from_bytes(bytes(rgb), "big")
                    self.assertEqual((word & 31, (word >> 5) & 3, (word >> 7) & 3), modes)

    def test_invalid_or_unbounded_face_paint_is_rejected(self):
        stl = b"MakerVault".ljust(80, b"\x00") + struct.pack("<I", 1) + b"\x00" * 50
        for modes in ({}, {"unknown": {0: 1}}, {"support": {}},
                      {"seam": {True: 1}}, {"seam": {"0": 1}},
                      {"support": {1: 1}}, {"support": {-1: 1}},
                      {"seam": {0: 3}}, {"extruder": {0: 2}}, {"extruder": {0: True}}):
            with self.subTest(modes=modes), self.assertRaises(CuraPaintError):
                encode_cura_face_paint(stl, tool_count=2, base_tool=0, by_mode=modes)
        for mesh in (stl[:-1], stl + b"\x00", b"  solid" + stl[7:],
                     stl[:80] + struct.pack("<I", 100001) + stl[84:]):
            with self.subTest(length=len(mesh)), self.assertRaises(CuraPaintError):
                encode_cura_face_paint(mesh, tool_count=1, base_tool=0, by_mode={"seam": {0: 1}})
        for count, base in ((0, 0), (17, 0), (True, 0), (1, 1), (1, True)):
            with self.subTest(count=count, base=base), self.assertRaises(CuraPaintError):
                encode_cura_face_paint(stl, tool_count=count, base_tool=base, by_mode={"seam": {0: 1}})
