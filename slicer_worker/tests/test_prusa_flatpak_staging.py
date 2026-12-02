"""Offline installer tests: publisher bytes are copied, not recompiled."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from slicer_worker.prusa_flatpak_staging import stage_official_prusa
from slicer_worker.prusa_flatpak_launcher import official_prusa_exec_prefix

APP_COMMIT = "a" * 64
RUNTIME_COMMIT = "b" * 64


def info(ref, version, commit):
    return ("Prusa native archive\n"
            f"  Ref: {ref}\n"
            f"  Version: {version}\n"
            "  Origin: flathub\n"
            "  Collection: org.flathub.Stable\n"
            f"  Commit: {commit}\n")


class UpstreamPrusaStageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.stage = root / "2.9.7"
        self.stage.mkdir()
        self.app = root / "publisher-app"
        self.runtime = root / "publisher-runtime"
        (self.app / "bin").mkdir(parents=True)
        (self.app / "share").mkdir()
        (self.runtime / "lib/x86_64-linux-gnu").mkdir(parents=True)
        self.executable = self.app / "bin/prusa-slicer"
        self.executable.write_bytes(bytes([127, 69, 76, 70, 2]) + b"official-publisher-unchanged")
        self.executable.chmod(0o555)
        self.loader = self.runtime / "lib/x86_64-linux-gnu/ld-linux-x86-64.so.2"
        self.loader.write_bytes(bytes([127, 69, 76, 70, 2]) + b"official-runtime-unchanged")
        self.loader.chmod(0o555)
        (self.app / "share/PrusaResearch.ini").write_text("publisher profile")
        self.official_app = info(
            "app/com.prusa3d.PrusaSlicer/x86_64/stable", "2.9.7", APP_COMMIT)
        self.official_runtime = info(
            "runtime/org.gnome.Platform/x86_64/50", "50", RUNTIME_COMMIT)
        self.target = Path(
            "/opt/engine-store/versions/prusaslicer/2.9.7/flatpak-app/bin/prusa-slicer")

    def install(self, **changes):
        return stage_official_prusa(
            self.stage, version=changes.get("version", "2.9.7"),
            app_files=self.app, runtime_files=self.runtime,
            app_info=changes.get("app_info", self.official_app),
            runtime_info=changes.get("runtime_info", self.official_runtime),
            installed_binary=self.target)

    def test_unmodified_publisher_files_and_runtime_are_staged_for_worker(self):
        entry = self.install()
        self.assertEqual(entry["app_commit"], APP_COMMIT)
        self.assertEqual(entry["runtime_commit"], RUNTIME_COMMIT)
        copied = self.stage / "flatpak-app/bin/prusa-slicer"
        self.assertEqual(copied.read_bytes(), self.executable.read_bytes())
        provenance = json.loads((self.stage / "official-flatpak.json").read_text())
        self.assertEqual(provenance["binary_sha256"],
                         hashlib.sha256(copied.read_bytes()).hexdigest())
        self.assertTrue((self.stage / "approved-identity.json").is_file())
        command = official_prusa_exec_prefix(copied)
        self.assertEqual(command[-1], str(copied))
        self.assertEqual(command[0],
                         str(self.stage / "flatpak-runtime" /
                             "lib/x86_64-linux-gnu/ld-linux-x86-64.so.2"))
        self.assertTrue((self.stage / "flatpak-app/share/PrusaResearch.ini").is_file())

    def test_forged_runtime_source_cannot_publish_version(self):
        for settings in (
            {"version": "2.9.8"},
            {"runtime_info": self.official_runtime.replace(
                "org.gnome.Platform", "org.evil.Platform")},
            {"runtime_info": self.official_runtime.replace(
                "Origin: flathub", "Origin: outsider")},
            {"runtime_info": self.official_runtime.replace(
                RUNTIME_COMMIT, "bad")},
            {"app_info": self.official_app.replace(
                "x86_64/stable", "aarch64/stable")},
        ):
            with self.subTest(settings=settings), self.assertRaises(ValueError):
                self.install(**settings)
            self.assertEqual(list(self.stage.iterdir()), [])

    def test_missing_native_elf_and_reuse_of_stage_are_refused(self):
        self.executable.chmod(0o755)
        self.executable.write_bytes(b"Windows ZIP is not native Linux ELF")
        with self.assertRaises(ValueError):
            self.install()
        # A partially populated stage must be cleaned by the caller.
        self.assertTrue(list(self.stage.iterdir()))
        with self.assertRaises(ValueError):
            self.install()


if __name__ == "__main__":
    unittest.main()
