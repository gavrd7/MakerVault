"""Offline tests for native launch of verified upstream Prusa + GNOME files."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from slicer_worker.prusa_flatpak_launcher import (
    PrusaFlatpakLaunchError, official_prusa_exec_prefix,
)

APP_COMMIT = "a" * 64
RUNTIME_COMMIT = "b" * 64


class UpstreamPrusaLoaderContractTests(unittest.TestCase):
    def setUp(self):
        self.scratch = TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.base = Path(self.scratch.name) / "versions" / "prusaslicer" / "2.9.7"
        self.binary = self.base / "flatpak-app" / "bin" / "prusa-slicer"
        self.loader = (self.base / "flatpak-runtime" / "lib" /
                       "x86_64-linux-gnu" / "ld-linux-x86-64.so.2")
        for path, contents in ((self.binary, b"\\x7fELFpublisher-prusa"),
                               (self.loader, b"\\x7fELFpublisher-runtime")):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(contents)
            path.chmod(0o555)
        self.identity = {
            "schema": 1, "engine": "prusaslicer", "version": "2.9.7",
            "app_ref": "app/com.prusa3d.PrusaSlicer/x86_64/stable",
            "app_commit": APP_COMMIT, "runtime_ref": "org.gnome.Platform/x86_64/50",
            "runtime_commit": RUNTIME_COMMIT, "origin": "flathub",
            "collection": "org.flathub.Stable",
            "binary_sha256": hashlib.sha256(self.binary.read_bytes()).hexdigest(),
            "loader_sha256": hashlib.sha256(self.loader.read_bytes()).hexdigest(),
            "loader_relative": "lib/x86_64-linux-gnu/ld-linux-x86-64.so.2",
        }
        self.publish()

    def publish(self):
        (self.base / "official-flatpak.json").write_text(json.dumps(self.identity))

    def test_verified_upstream_native_loader_has_bounded_fixed_library_roots(self):
        result = official_prusa_exec_prefix(self.binary)
        self.assertEqual(result[0], str(self.loader))
        self.assertEqual(result[1], "--library-path")
        self.assertEqual(result[3], str(self.binary))
        self.assertIn(str(self.base / "flatpak-runtime" / "lib"), result[2])
        self.assertIn(str(self.base / "flatpak-app" / "lib"), result[2])
        self.assertEqual(len(result), 4)

    def test_legacy_native_binary_does_not_acquire_new_launcher(self):
        old = self.base / "bin" / "prusa-slicer"
        old.parent.mkdir()
        old.write_bytes(b"original reviewer version")
        self.assertEqual(official_prusa_exec_prefix(old), [str(old)])

    def test_fail_closed_when_publisher_metadata_or_bytes_change(self):
        tamper = (
            {"app_ref": "app/com.fake.PrusaSlicer/x86_64/stable"},
            {"origin": "my-custom-repo"},
            {"collection": "org.fake"},
            {"app_commit": "broken"},
            {"runtime_commit": "broken"},
            {"runtime_ref": "org.gnome.Platform/aarch64/50"},
            {"runtime_ref": "org.gnome.Platform/x86_64/beta"},
            {"version": "2.9.8"},
            {"loader_relative": "../escape/ld-linux-x86-64.so.2"},
            {"loader_relative": "/etc/ld-linux-x86-64.so.2"},
            {"loader_relative": "lib//ld-linux-x86-64.so.2"},
        )
        for changes in tamper:
            with self.subTest(changes=changes):
                self.identity.update(changes)
                self.publish()
                with self.assertRaises(PrusaFlatpakLaunchError):
                    official_prusa_exec_prefix(self.binary)
                self.setUp_identity_only()

        with (self.base / "official-flatpak.json").open("a") as target:
            target.write("\n" * 5000)
        with self.assertRaises(PrusaFlatpakLaunchError):
            official_prusa_exec_prefix(self.binary)

        self.publish()
        self.binary.chmod(0o755)
        self.binary.write_bytes(b"modified Prusa binary")
        with self.assertRaises(PrusaFlatpakLaunchError):
            official_prusa_exec_prefix(self.binary)

    def setUp_identity_only(self):
        self.identity = {
            **self.identity,
            "app_ref": "app/com.prusa3d.PrusaSlicer/x86_64/stable",
            "origin": "flathub", "collection": "org.flathub.Stable",
            "app_commit": APP_COMMIT, "runtime_commit": RUNTIME_COMMIT,
            "runtime_ref": "org.gnome.Platform/x86_64/50", "version": "2.9.7",
            "loader_relative": "lib/x86_64-linux-gnu/ld-linux-x86-64.so.2",
        }
        self.publish()

    def test_missing_identity_and_invalid_loader_are_refused(self):
        (self.base / "official-flatpak.json").unlink()
        with self.assertRaises(PrusaFlatpakLaunchError):
            official_prusa_exec_prefix(self.binary)
        self.publish()
        self.loader.unlink()
        with self.assertRaises(PrusaFlatpakLaunchError):
            official_prusa_exec_prefix(self.binary)


if __name__ == "__main__":
    unittest.main()
