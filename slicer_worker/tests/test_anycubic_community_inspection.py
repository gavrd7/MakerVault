import hashlib
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from slicer_worker.anycubic_community_inspection import (
    inspect_appimage, inspect_tree, squashfs_offset,
)


class CommunityInspectionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.payload = self.root / "payload"
        for name in ("bin", "lib", "resources/profiles"):
            (self.payload / name).mkdir(parents=True, exist_ok=True)
        elf = bytearray(64)
        elf[:7] = b"\x7fELF\x02\x01\x01"
        struct.pack_into("<H", elf, 18, 62)
        (self.payload / "bin/AnycubicSlicerNext").write_bytes(elf)
        (self.payload / "resources/build-version.txt").write_text("2.0.0.7")

    def test_manifest_is_not_approval(self):
        result = inspect_tree(self.payload, "2.0.0.7")
        self.assertFalse(result["runtime_approved"])
        self.assertFalse(result["publisher_signature_verified"])
        self.assertIn("bin/AnycubicSlicerNext", result["files"])

    def test_wrong_version(self):
        with self.assertRaises(ValueError):
            inspect_tree(self.payload, "2.0.0.8")

    def test_escaping_link(self):
        (self.payload / "lib/escape").symlink_to(self.root)
        with self.assertRaises(ValueError):
            inspect_tree(self.payload, "2.0.0.7")

    def test_setuid(self):
        (self.payload / "bin/AnycubicSlicerNext").chmod(0o4755)
        with self.assertRaises(ValueError):
            inspect_tree(self.payload, "2.0.0.7")

    def test_offset(self):
        image = bytearray(224)
        image[:7] = b"\x7fELF\x02\x01\x01"
        image[8:11] = b"AI\x02"
        struct.pack_into("<H", image, 18, 62)
        struct.pack_into("<Q", image, 40, 64)
        struct.pack_into("<HH", image, 58, 64, 1)
        image[128:132] = b"hsqs"
        struct.pack_into("<Q", image, 168, 96)
        path = self.root / "candidate.AppImage"
        path.write_bytes(image)
        self.assertEqual(squashfs_offset(path), 128)
        image[128] = 0
        path.write_bytes(image)
        with self.assertRaises(ValueError):
            squashfs_offset(path)

    def test_bad_hash_never_extracts(self):
        path = self.root / "candidate.AppImage"
        path.write_bytes(b"bad")
        with patch("slicer_worker.anycubic_community_inspection.subprocess.run") as run:
            with self.assertRaises(ValueError):
                inspect_appimage(path, expected_sha256="a"*64, expected_size=3,
                                 expected_version="2.0.0.7")
            run.assert_not_called()
