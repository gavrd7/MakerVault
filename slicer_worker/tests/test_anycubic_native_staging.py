"""Anycubic candidate runtime retains original native ELF and isolates resources."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from slicer_worker.anycubic_native_staging import (
    AnycubicStageError, prepare_official_anycubic_candidate,
)


class AnycubicNativeStagingTests(TestCase):
    def fixture(self, root):
        binary = root / "usr/bin/AnycubicSlicerNext"
        resources = root / "usr/share/AnycubicSlicerNext/resources"
        libraries = root / "usr/lib"
        binary.parent.mkdir(parents=True)
        resources.mkdir(parents=True)
        libraries.mkdir(parents=True)
        binary.write_bytes(b"\x7fELF" + b"intact-original-binary")
        (resources / "build-version.txt").write_text("2.0.0.7")
        (libraries / "libtest.so").write_bytes(b"library")
        extra = root / "usr/share/AnycubicSlicerNext/plugins"
        extra.mkdir(parents=True)
        (extra / "native-plugin.txt").write_text("intact")
        return binary

    def test_unchanged_binary_and_resource_relocation(self):
        with TemporaryDirectory() as tmp:
            parent = Path(tmp)
            original = self.fixture(parent / "source")
            candidate = parent / "candidate"
            result = prepare_official_anycubic_candidate(parent / "source", candidate)
            self.assertEqual((candidate / "bin/AnycubicSlicerNext").read_bytes(),
                             original.read_bytes())
            self.assertEqual((candidate / "resources/build-version.txt").read_text(),
                             "2.0.0.7")
            self.assertEqual((candidate / "share/AnycubicSlicerNext/plugins/native-plugin.txt").read_text(), "intact")
            launcher = (candidate / "AppRun").read_text()
            self.assertIn("ANYCUBIC_RESOURCES_PATH", launcher)
            self.assertIn("LD_LIBRARY_PATH", launcher)
            self.assertEqual(result["application_version"], "2.0.0.7")
            self.assertFalse(result["activation_approved"])
            self.assertFalse(result["cli_verified"])

    def test_unsafe_outside_symlink_refused_before_staging(self):
        with TemporaryDirectory() as tmp:
            parent = Path(tmp)
            self.fixture(parent / "source")
            (parent / "source/usr/lib/escape").symlink_to("/etc/passwd")
            with self.assertRaises(AnycubicStageError):
                prepare_official_anycubic_candidate(parent / "source",
                                                   parent / "candidate")
            self.assertFalse((parent / "candidate").exists())
