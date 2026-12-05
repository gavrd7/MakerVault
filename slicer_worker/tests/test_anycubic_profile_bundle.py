"""Installed Anycubic profile catalogue never falls back to stale source."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from slicer_worker.anycubic_profile_bundle import (
    search_installed_anycubic_profiles, AnycubicBundleError,
)


class AnycubicVersionPinnedNativeProfileTests(TestCase):
    def make_fixture(self, directory):
        root = Path(directory)
        vendor = root / "resources/profiles/Anycubic"
        machine = vendor / "machine"
        process = vendor / "process"
        filament = vendor / "filament"
        for folder in (machine, process, filament):
            folder.mkdir(parents=True, exist_ok=True)
        (root / "resources/build-version.txt").write_text("2.0.0.7")
        for folder, name in (
            (machine, "Anycubic Kobra X 0.4 nozzle"),
            (process, "0.20mm Standard @Anycubic Kobra X 0.4 nozzle"),
            (filament, "Anycubic PLA @Anycubic Kobra X 0.4 nozzle"),
        ):
            (folder / (name + ".json")).write_text(json.dumps({"name": name}))
        payload = {"name": "Anycubic", "machine_list": [], "process_list": [], "filament_list": []}
        for kind, folder, name in (
            ("machine_list", "machine", "Anycubic Kobra X 0.4 nozzle"),
            ("process_list", "process", "0.20mm Standard @Anycubic Kobra X 0.4 nozzle"),
            ("filament_list", "filament", "Anycubic PLA @Anycubic Kobra X 0.4 nozzle"),
        ):
            payload[kind].append({"name": name, "sub_path": folder + "/" + name + ".json"})
        (root / "resources/profiles/Anycubic.json").write_text(json.dumps(payload))
        return root

    def test_bundled_exact_version_lists_native_kobra_x_presets(self):
        with TemporaryDirectory() as name:
            root = self.make_fixture(name)
            for kind in ("printer", "process", "filament"):
                result = search_installed_anycubic_profiles(
                    root, version="2.0.0.7", kind=kind, query="Kobra X")
                self.assertEqual(result["total_matches"], 1)
                self.assertEqual(result["engine"], "anycubicslicernext")
                self.assertEqual(len(result["profiles"][0]["sha256"]), 64)
                self.assertEqual(result["import_status"], "candidate_only")

    def test_mismatched_version_and_catalogue_escape_fail_closed(self):
        with TemporaryDirectory() as name:
            root = self.make_fixture(name)
            with self.assertRaises(AnycubicBundleError):
                search_installed_anycubic_profiles(root, version="2.0.0.6", kind="printer")
            index = root / "resources/profiles/Anycubic.json"
            data = json.loads(index.read_text())
            data["machine_list"][0]["sub_path"] = "machine/../../secret.json"
            index.write_text(json.dumps(data))
            with self.assertRaises(AnycubicBundleError):
                search_installed_anycubic_profiles(root, version="2.0.0.7", kind="printer")
