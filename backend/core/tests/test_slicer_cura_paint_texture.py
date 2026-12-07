"""Inspect Cura 5.14 native packed paint PNG without accepting arbitrary metadata."""
from io import BytesIO
import json
import struct
import zlib
from PIL import Image, PngImagePlugin
from django.test import SimpleTestCase

from core.slicer_cura_paint_texture import (
    CuraPaintError, inspect_cura_paint_texture,
)


def native_texture(mapping, size=(16, 16)):
    output = BytesIO()
    info = PngImagePlugin.PngInfo()
    info.add_text("Description", json.dumps(mapping))
    Image.new("RGBA", size, (0, 0, 0, 0)).save(
        output, format="PNG", pnginfo=info,
    )
    return output.getvalue()


class CuraPaintTextureTests(SimpleTestCase):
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
