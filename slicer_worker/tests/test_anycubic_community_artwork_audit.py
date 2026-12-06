"""Real file-format checks for version-scoped native bed artwork."""
import binascii
import json
from pathlib import Path
import struct
import tempfile
import unittest
import zlib

from slicer_worker.anycubic_community_artwork_audit import (
    _png, _svg, _stl, audit_native_bed_artwork,
)


class CommunityArtworkAuditTests(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        self.root = Path(self.work.name)
        vendor = self.root / "resources/profiles/TestVendor"
        vendor.mkdir(parents=True)
        self.vendor = vendor
        (self.root / "resources/build-version.txt").write_text("2.0.0.7")
        self.texture = vendor / "Test Model_buildplate_texture.svg"
        self.texture.write_text('<svg xmlns="http://www.w3.org/2000/svg"><rect width="10" height="10"/></svg>')
        self.model = vendor / "Test Model_buildplate_model.stl"
        payload = bytearray(84)
        struct.pack_into("<I", payload, 80, 1)
        payload.extend(struct.pack("<12fH", 0,0,1, 0,0,0, 20,0,0, 0,20,0, 0))
        self.model.write_bytes(payload)

    def test_real_asset_inventory_and_bounds(self):
        evidence = audit_native_bed_artwork(self.root, expected_version="2.0.0.7")
        self.assertEqual((evidence["texture_count"], evidence["geometry_count"]), (1, 1))
        geometry = next(row for row in evidence["assets"] if row["kind"] == "model")
        self.assertEqual(geometry["bounds_xyz_mm"][:2],
                         [[0.0, 20.0], [0.0, 20.0]])
        self.assertFalse(evidence["runtime_approved"])
        self.assertFalse(evidence["slicing_required"])

    def test_rejects_script_or_remote_svg(self):
        for bad in (
            '<svg xmlns="http://www.w3.org/2000/svg"><script/></svg>',
            '<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"/>',
            '<svg xmlns="http://www.w3.org/2000/svg"><use href="https://bad.example/a"/></svg>',
            '<!DOCTYPE svg><svg xmlns="http://www.w3.org/2000/svg"/>',
        ):
            self.texture.write_text(bad)
            with self.assertRaises(ValueError):
                audit_native_bed_artwork(self.root, expected_version="2.0.0.7")

    def test_escaping_artwork_and_version_are_rejected(self):
        self.texture.unlink()
        self.texture.symlink_to("/etc/passwd")
        with self.assertRaises(ValueError):
            audit_native_bed_artwork(self.root, expected_version="2.0.0.7")
        self.texture.unlink()
        with self.assertRaises(ValueError):
            audit_native_bed_artwork(self.root, expected_version="2.0.0.8")

    def test_png_checks_header_and_dimensions(self):
        payload = bytearray(b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR")
        data = struct.pack(">IIBBBBB", 24, 24, 8, 6, 0, 0, 0)
        payload.extend(data)
        payload.extend(struct.pack(">I", zlib.crc32(b"IHDR" + data) & 0xffffffff))
        path = self.vendor / "other_buildplate_texture.png"
        path.write_bytes(payload)
        self.assertEqual(_png(path)["width"], 24)
        path.write_bytes(payload[:-1] + b"\0")
        with self.assertRaises(ValueError):
            _png(path)

    def test_nonfinite_geometry_fails(self):
        payload = bytearray(self.model.read_bytes())
        struct.pack_into("<f", payload, 84 + 12, float("nan"))
        self.model.write_bytes(payload)
        with self.assertRaises(ValueError):
            _stl(self.model)
