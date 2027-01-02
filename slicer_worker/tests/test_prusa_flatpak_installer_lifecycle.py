"""Native engine-store lifecycle contract for official Prusa Flathub installs.

Downloads and native execution are separately covered by signed CI.
These tests verify the installer uses the existing atomically versioned
engine store and does not replace or remove other active slicer engines.
"""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from slicer_worker import engine_installer_service as installer
from slicer_worker.engine_store_admin import _manifest, _write, rollback
from slicer_worker.engine_store_lifecycle import (
    activate_installed, installed_versions, uninstall_engine)


def digest(data):
    return hashlib.sha256(data).hexdigest()


class OfficialPrusaInstallLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Path(self.temp.name)
        self.home = self.store / ".prusa-flatpak-installer" / ".local/share/flatpak"
        self.app = self.home / ("app/com.prusa3d.PrusaSlicer/x86_64/stable/" + "a"*64)
        self.runtime = self.home / ("runtime/org.gnome.Platform/x86_64/50/" + "b"*64)
        (self.app / "files/bin").mkdir(parents=True)
        (self.runtime / "files/lib/x86_64-linux-gnu").mkdir(parents=True)
        binary = self.app / "files/bin/prusa-slicer"
        binary.write_bytes(bytes([127,69,76,70,2]) + b"untouched upstream")
        binary.chmod(0o555)
        loader = self.runtime / "files/lib/x86_64-linux-gnu/ld-linux-x86-64.so.2"
        loader.write_bytes(bytes([127,69,76,70,2]) + b"GNOME publisher ELF loader")
        loader.chmod(0o555)
        self.app_info = (
            "Ref: app/com.prusa3d.PrusaSlicer/x86_64/stable\n"
            "Version: 2.9.7\nOrigin: flathub\n"
            "Collection: org.flathub.Stable\nCommit: " + "a"*64 + "\n")
        self.runtime_info = (
            "Ref: runtime/org.gnome.Platform/x86_64/50\n"
            "Version: 50\nOrigin: flathub\n"
            "Collection: org.flathub.Stable\nCommit: " + "b"*64 + "\n")
        self.release = {
            "engine": "prusaslicer", "version": "2.9.7",
            "source": "official-flathub", "bundle_sha256": "a"*64,
            "bundle_url": None,
        }
        self.patches = [
            patch.object(installer, "STORE", self.store),
            patch.object(installer, "ensure_flathub"),
            patch.object(installer, "discover_official_prusa", return_value=self.release),
            patch.object(installer, "discover_official_prusa_versions", return_value=[self.release]),
            patch.object(installer, "run_flatpak", side_effect=lambda store, args, **kwargs: self.app_info if args[0] == "remote-info" else ""),
            patch.object(installer, "installed_official_prusa", return_value=(
                self.app_info, str(self.app), self.runtime_info, str(self.runtime))),
            patch.object(installer, "verify_official_prusa_native", return_value=3737),
            patch.object(installer, "_write_operation"),
        ]
        for scope in self.patches:
            scope.start()
            self.addCleanup(scope.stop)

    def test_app_version_is_installed_and_other_engine_survives_rollback(self):
        orca = self.store / "versions/orcaslicer/2.5.0/orcaslicer.AppImage"
        orca.parent.mkdir(parents=True)
        orca.write_bytes(b"old verified Orca untouched")
        old = {"binary": str(orca), "version": "2.5.0",
               "binary_sha256": digest(orca.read_bytes())}
        _write(self.store, {"schema_version": 1, "engines": {"orcaslicer": old}})
        installer._install_official_prusa("test-operation", self.release)
        failure = installer._write_operation.call_args if hasattr(installer._write_operation, "call_args") else None
        manifest = _manifest(self.store)["engines"]
        self.assertIn("prusaslicer", manifest, "Installation did not activate: " + str(failure))
        self.assertEqual(manifest["orcaslicer"], old)
        self.assertEqual(manifest["prusaslicer"]["version"], "2.9.7")
        binary = Path(manifest["prusaslicer"]["binary"])
        self.assertEqual(binary.read_bytes(), (self.app / "files/bin/prusa-slicer").read_bytes())
        versions = installed_versions(self.store)
        self.assertTrue(versions["prusaslicer"][0]["active"])
        self.assertTrue((binary.parent.parent.parent / "official-flatpak.json").is_file())

        rollback(self.store)
        self.assertEqual(_manifest(self.store)["engines"], {"orcaslicer": old})
        activate_installed(self.store, "prusaslicer", "2.9.7")
        self.assertIn("prusaslicer", _manifest(self.store)["engines"])
        uninstall_engine(self.store, "prusaslicer")
        self.assertEqual(_manifest(self.store)["engines"], {"orcaslicer": old})
        self.assertEqual(orca.read_bytes(), b"old verified Orca untouched")

    def test_uninstall_service_cleans_private_deployment_and_reinstall_works(self):
        installer._install_official_prusa("test-operation", self.release)
        with patch("slicer_worker.prusa_flatpak_distribution.cleanup_official_prusa") as cleanup:
            installer._lifecycle_operation("remove", "prusaslicer", "all", "uninstall")
            cleanup.assert_called_once_with(self.store)
        self.assertNotIn("prusaslicer", _manifest(self.store)["engines"])
        installer._install_official_prusa("reinstall", self.release)
        self.assertIn("prusaslicer", _manifest(self.store)["engines"])

    def test_update_preserves_previous_prusa_version_until_explicit_switch(self):
        installer._install_official_prusa("initial", self.release)
        prior = _manifest(self.store)["engines"]["prusaslicer"]
        prior_binary = Path(prior["binary"])
        self.assertTrue(prior_binary.is_file())
        before = prior_binary.read_bytes()

        # Separate fixture representing a second signed package. The native
        # acceptance itself is exercised by the dedicated Flathub workflow.
        updated_info = self.app_info.replace("2.9.7", "2.9.8").replace("a"*64, "c"*64)
        (self.app / "files/bin/prusa-slicer").chmod(0o755)
        (self.app / "files/bin/prusa-slicer").write_bytes(bytes([127,69,76,70,2]) + b"new upstream fixture")
        with patch.object(installer, "run_flatpak",
                          side_effect=lambda store, args, **kwargs: updated_info if args[0] == "remote-info" else ""), \
             patch.object(installer, "installed_official_prusa", return_value=(
                 updated_info, str(self.app), self.runtime_info, str(self.runtime))):
            installer._install_official_prusa("update", {
                **self.release, "version": "2.9.8", "bundle_sha256": "c"*64})

        self.assertEqual(_manifest(self.store)["engines"]["prusaslicer"], prior)
        self.assertEqual(prior_binary.read_bytes(), before)
        self.assertEqual({row["version"]: row["active"] for row in
                          installed_versions(self.store)["prusaslicer"]},
                         {"2.9.7": True, "2.9.8": False})
        activate_installed(self.store, "prusaslicer", "2.9.8")
        self.assertEqual(_manifest(self.store)["engines"]["prusaslicer"]["version"], "2.9.8")
        rollback(self.store)
        self.assertEqual(_manifest(self.store)["engines"]["prusaslicer"], prior)

    def test_wrong_source_or_existing_same_version_never_replaced(self):
        installer._install_official_prusa(
            "test-operation", {**self.release, "source": "unapproved"})
        self.assertFalse((self.store / "versions/prusaslicer/2.9.7").exists())

        installer._install_official_prusa("test-operation", self.release)
        self.assertIn("prusaslicer", _manifest(self.store)["engines"],
                      str(installer._write_operation.call_args))
        current = _manifest(self.store)["engines"]["prusaslicer"]
        installer._install_official_prusa("test-operation", self.release)
        self.assertEqual(_manifest(self.store)["engines"]["prusaslicer"], current)


if __name__ == "__main__":
    unittest.main()
