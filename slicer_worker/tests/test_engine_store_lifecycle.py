"""Installed slicer version switching/removal must never cross engine boundaries."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from slicer_worker.engine_store_admin import _manifest, _write
from slicer_worker.engine_store_lifecycle import (
    IDENTITY, activate_installed, installed_versions, uninstall_engine,
)


class EngineLifecycleTests(TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Path(self.temp.name)
        (self.store / "versions").mkdir()
        self.orca_current = self.make_engine("orcaslicer", "2.5.0")
        self.orca_old = self.make_engine("orcaslicer", "2.4.2")
        self.creality = self.make_engine("crealityprint", "7.3.1")
        _write(self.store, {"schema_version": 1, "engines": {
            "orcaslicer": self.orca_current,
            "crealityprint": self.creality,
        }})

    def make_engine(self, engine, version):
        root = self.store / "versions" / engine / version
        root.mkdir(parents=True)
        binary = root / (engine + ".AppImage")
        binary.write_bytes((engine + ":" + version).encode())
        binary.chmod(0o555)
        digest = hashlib.sha256(binary.read_bytes()).hexdigest()
        identity = {"engine": engine, "version": version, "binary": str(binary),
                    "binary_sha256": digest}
        (root / IDENTITY).write_text(json.dumps(identity))
        return {"version": version, "binary": str(binary), "binary_sha256": digest}

    def test_installed_version_inventory_is_engine_specific(self):
        versions = installed_versions(self.store)
        self.assertEqual({x["version"] for x in versions["orcaslicer"]}, {"2.4.2", "2.5.0"})
        self.assertEqual([x["version"] for x in versions["crealityprint"]], ["7.3.1"])
        self.assertTrue(next(x for x in versions["orcaslicer"] if x["version"] == "2.5.0")["active"])

    def test_numeric_prerelease_retains_channel_when_catalogue_unavailable(self):
        beta = self.make_engine("bambustudio", "02.10.00.01")
        channel = Path(beta["binary"]).parent / "release-channel.json"
        metadata = {"engine":"bambustudio","version":beta["version"],
                    "binary_sha256":beta["binary_sha256"],"prerelease":True}
        channel.write_text(json.dumps(metadata))
        self.assertTrue(installed_versions(self.store)["bambustudio"][0]["prerelease"])
        channel.write_text(json.dumps({**metadata,"binary_sha256":"0"*64}))
        self.assertNotIn("prerelease",installed_versions(self.store)["bambustudio"][0])

    def test_status_inventory_reads_selections_once_per_poll_and_keeps_legacy_versions(self):
        # Legacy versions may have no identity file and fall back to the
        # active or previous selection; neither source should be cached.
        active_path = self.store / "active.json"
        previous_path = self.store / "previous.json"
        old = json.loads((Path(self.orca_old["binary"]).parent / IDENTITY).read_text())
        (Path(self.orca_old["binary"]).parent / IDENTITY).unlink()
        (Path(self.creality["binary"]).parent / IDENTITY).unlink()
        previous_path.write_text(json.dumps({"schema_version": 1, "engines": {
            "orcaslicer": {key: value for key, value in old.items() if key != "engine"},
        }}))
        reads = []
        read_text = Path.read_text

        def count_reads(path, *args, **kwargs):
            if path in {active_path, previous_path}:
                reads.append(path)
            return read_text(path, *args, **kwargs)

        with patch.object(Path, "read_text", count_reads):
            versions = installed_versions(self.store)
        self.assertEqual(reads, [active_path, previous_path])
        self.assertEqual([(row["version"], row["active"]) for row in versions["orcaslicer"]],
                         [("2.5.0", True), ("2.4.2", False)])
        self.assertTrue(versions["crealityprint"][0]["active"])
        previous_path.unlink()
        self.assertEqual([row["version"] for row in installed_versions(self.store)["orcaslicer"]],
                         ["2.5.0"])

    def test_status_inventory_tolerates_rollback_snapshot_removed_during_read(self):
        snapshot = self.store / "previous.json"
        snapshot.write_text(json.dumps(_manifest(self.store)))
        read_text = Path.read_text

        def concurrently_removed(path, *args, **kwargs):
            if path == snapshot:
                path.unlink()
            return read_text(path, *args, **kwargs)

        with patch.object(Path, "read_text", concurrently_removed):
            versions = installed_versions(self.store)
        self.assertFalse(snapshot.exists())
        self.assertTrue(any(row["active"] for row in versions["orcaslicer"]))
        self.assertTrue(versions["crealityprint"][0]["active"])

    def test_status_inventory_tolerates_engine_root_removed_during_iteration(self):
        root = self.store / "versions" / "orcaslicer"
        iterdir = Path.iterdir

        def concurrently_removed(path):
            if path == root:
                raise FileNotFoundError(path)
            return iterdir(path)

        with patch.object(Path, "iterdir", concurrently_removed):
            versions = installed_versions(self.store)
        self.assertEqual(versions["orcaslicer"], [])
        self.assertTrue(versions["crealityprint"][0]["active"])

    def test_downgrade_and_reupgrade_only_change_selected_engine(self):
        activate_installed(self.store, "orcaslicer", "2.4.2")
        active = _manifest(self.store)["engines"]
        self.assertEqual(active["orcaslicer"]["version"], "2.4.2")
        self.assertEqual(active["crealityprint"], self.creality)
        activate_installed(self.store, "orcaslicer", "2.5.0")
        self.assertEqual(_manifest(self.store)["engines"]["orcaslicer"]["version"], "2.5.0")
        self.assertTrue((self.store / "versions" / "orcaslicer" / "2.4.2").is_dir())

    def test_orca_253_upgrade_and_250_rollback_preserve_other_engines(self):
        new = self.make_engine("orcaslicer", "2.5.3")
        self.assertEqual(
            {x["version"] for x in installed_versions(self.store)["orcaslicer"]},
            {"2.4.2", "2.5.0", "2.5.3"},
        )
        activate_installed(self.store, "orcaslicer", "2.5.3")
        active = _manifest(self.store)["engines"]
        self.assertEqual(active["orcaslicer"], new)
        self.assertEqual(active["crealityprint"], self.creality)
        self.assertTrue(Path(self.orca_current["binary"]).exists())
        self.assertTrue(next(row for row in installed_versions(self.store)["orcaslicer"]
                             if row["version"] == "2.5.3")["active"])
        activate_installed(self.store, "orcaslicer", "2.5.0")
        active = _manifest(self.store)["engines"]
        self.assertEqual(active["orcaslicer"], self.orca_current)
        self.assertEqual(active["crealityprint"], self.creality)
        self.assertTrue(Path(new["binary"]).exists())

    def test_orca_254_activation_and_253_rollback_keep_both_versions(self):
        previous = self.make_engine("orcaslicer", "2.5.3")
        activate_installed(self.store, "orcaslicer", "2.5.3")
        candidate = self.make_engine("orcaslicer", "2.5.4")
        self.assertEqual(_manifest(self.store)["engines"]["orcaslicer"], previous)
        activate_installed(self.store, "orcaslicer", "2.5.4")
        self.assertEqual(_manifest(self.store)["engines"]["orcaslicer"], candidate)
        activate_installed(self.store, "orcaslicer", "2.5.3")
        active = _manifest(self.store)["engines"]
        self.assertEqual(active["orcaslicer"], previous)
        self.assertEqual(active["crealityprint"], self.creality)
        self.assertTrue(Path(candidate["binary"]).is_file())

    def test_orca_253_tamper_cannot_replace_active_250(self):
        new = self.make_engine("orcaslicer", "2.5.3")
        path = Path(new["binary"])
        path.chmod(0o755)
        path.write_bytes(b"unreviewed replacement")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            activate_installed(self.store, "orcaslicer", "2.5.3")
        self.assertEqual(_manifest(self.store)["engines"]["orcaslicer"],
                         self.orca_current)

    def test_inactive_binary_tamper_fails_closed(self):
        binary = Path(self.orca_old["binary"])
        binary.chmod(0o755)
        binary.write_bytes(b"unexpected binary replacement")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            activate_installed(self.store, "orcaslicer", "2.4.2")
        self.assertEqual(_manifest(self.store)["engines"]["orcaslicer"], self.orca_current)

    def test_uninstall_one_engine_preserves_other_and_models(self):
        models = self.store / "models.gcode"
        models.write_text("G1 X1")
        result = uninstall_engine(self.store, "orcaslicer")
        self.assertNotIn("orcaslicer", result["engines"])
        self.assertEqual(_manifest(self.store)["engines"], {"crealityprint": self.creality})
        self.assertFalse((self.store / "versions" / "orcaslicer").exists())
        self.assertTrue(Path(self.creality["binary"]).exists())
        self.assertEqual(models.read_text(), "G1 X1")
        self.assertFalse((self.store / "previous.json").exists())

    def test_uninstall_unknown_engine_or_symlinked_version_refused(self):
        with self.assertRaises(ValueError):
            uninstall_engine(self.store, "../crealityprint")
        root = self.store / "versions" / "orcaslicer"
        link = root / "2.3.0"
        link.symlink_to(self.store / "versions" / "crealityprint", target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "unsafe"):
            uninstall_engine(self.store, "orcaslicer")
        self.assertEqual(_manifest(self.store)["engines"]["orcaslicer"], self.orca_current)
        self.assertTrue(Path(self.creality["binary"]).exists())
