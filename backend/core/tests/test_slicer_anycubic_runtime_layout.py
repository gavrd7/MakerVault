"""Ensure Anycubic's unmodified DEB layout can be inspected without execution."""
import os
from pathlib import Path
import tempfile
from django.test import SimpleTestCase

from slicer_worker.anycubic_runtime_layout import (
    inspect_extracted_anycubic, AnycubicRuntimeLayoutError,
)


class AnycubicExtractedRuntimeTests(SimpleTestCase):
    def make_tree(self, root, version="2.0.0.7"):
        binary = root / "usr/bin/AnycubicSlicerNext"
        resources = root / "usr/share/AnycubicSlicerNext/resources"
        binary.parent.mkdir(parents=True, exist_ok=True)
        resources.mkdir(parents=True, exist_ok=True)
        binary.write_bytes(b"\x7fELF" + b"fixture")
        (resources / "build-version.txt").write_text(version)
        return binary, resources

    def test_exact_native_layout_is_inspectable(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            self.make_tree(root)
            result = inspect_extracted_anycubic(root)
            self.assertEqual(result["application_version"], "2.0.0.7")
            self.assertEqual(len(result["binary_sha256"]), 64)
            self.assertFalse(result["headless_cli_verified"])
            self.assertFalse(result["worker_installation_approved"])

    def test_missing_version_and_symlink_escape_fail_closed(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            _, resources = self.make_tree(root)
            (resources / "build-version.txt").unlink()
            with self.assertRaises(AnycubicRuntimeLayoutError):
                inspect_extracted_anycubic(root)
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            self.make_tree(root)
            binary = root / "usr/bin/AnycubicSlicerNext"
            binary.unlink()
            binary.symlink_to("/usr/bin/env")
            with self.assertRaises(AnycubicRuntimeLayoutError):
                inspect_extracted_anycubic(root)
