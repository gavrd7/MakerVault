"""Official Anycubic DEB checksum and control verification; no execution."""
import hashlib
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch

from slicer_worker.anycubic_deb_inspection import (
    AnycubicDebInspectionError, inspect_official_deb,
)


class AnycubicDebInspectionTests(TestCase):
    def test_checksum_and_control_fields_are_required(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "official.deb"
            file.write_bytes(b"synthetic fixture, not an actual DEB")
            expected = hashlib.sha256(file.read_bytes()).hexdigest()
            with patch("slicer_worker.anycubic_deb_inspection._read_dpkg_field",
                       side_effect=["anycubicslicernext", "2.0.0.7", "amd64"]) as field:
                row = inspect_official_deb(file, expected_sha256=expected)
            self.assertEqual(field.call_count, 3)
            self.assertEqual(row["version"], "2.0.0.7")
            self.assertFalse(row["runtime_approved"])
            self.assertFalse(row["binary_executed"])
            with self.assertRaises(AnycubicDebInspectionError):
                inspect_official_deb(file, expected_sha256="0" * 64)

    def test_rejects_wrong_architecture(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "official.deb"
            file.write_bytes(b"fixture")
            digest = hashlib.sha256(file.read_bytes()).hexdigest()
            with patch("slicer_worker.anycubic_deb_inspection._read_dpkg_field",
                       side_effect=["anycubicslicernext", "2.0.0.7", "arm64"]):
                with self.assertRaises(AnycubicDebInspectionError):
                    inspect_official_deb(file, expected_sha256=digest)
