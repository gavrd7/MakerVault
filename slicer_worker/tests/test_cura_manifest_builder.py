"""Staged Cura runtime manifest generator regression tests.

These fixtures never claim a real official binary and never run a process.
"""
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from slicer_worker.cura_manifest_builder import build_cura_staging_manifest
from slicer_worker.cura_runtime_manifest import read_staged_cura_runtime
from slicer_worker.runner import WorkerError


class CuraManifestBuilderTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.defs = self.root / "resources" / "definitions"
        self.defs.mkdir(parents=True)
        self.engine = self.root / "CuraEngine"
        self.engine.write_bytes(b"offline fake CuraEngine fixture")
        self.engine.chmod(0o500)
        self._write("fdmprinter", {"version": 2, "name": "Base"})
        self._write("creality_base", {"version": 2, "name": "Creality",
                                      "inherits": "fdmprinter"})
        self._write("creality_ender3", {"version": 2, "name": "Ender",
                                        "inherits": "creality_base"})

    def _write(self, ident, document):
        (self.defs / (ident + ".def.json")).write_text(json.dumps(document))

    def test_generated_manifest_passes_staged_reader(self):
        path = build_cura_staging_manifest(
            self.root, version="5.14.0", machine_id="creality_ender3",
        )
        self.assertTrue(path.exists())
        manifest = json.loads(path.read_text())
        self.assertEqual(set(manifest["parent_hashes"]), {
            "creality_base.def.json", "fdmprinter.def.json",
        })
        runtime = read_staged_cura_runtime(self.root)
        self.assertEqual(runtime.version, "5.14.0")
        self.assertEqual(runtime.binary_sha256, sha256(self.engine.read_bytes()).hexdigest())
        self.assertEqual(runtime.parent_hashes, manifest["parent_hashes"])
        self.assertEqual(runtime.definition_sha256, sha256(
            (self.defs / "creality_ender3.def.json").read_bytes()).hexdigest())

    def test_manifest_never_overwritten(self):
        build_cura_staging_manifest(
            self.root, version="5.14.0", machine_id="creality_ender3")
        original = (self.root / "runtime-manifest.json").read_bytes()
        with self.assertRaises(WorkerError):
            build_cura_staging_manifest(
                self.root, version="5.14.0", machine_id="fdmprinter")
        self.assertEqual((self.root / "runtime-manifest.json").read_bytes(), original)

    def test_symlinked_parent_rejected(self):
        real = self.defs / "original.def.json"
        real.write_bytes((self.defs / "fdmprinter.def.json").read_bytes())
        (self.defs / "fdmprinter.def.json").unlink()
        (self.defs / "fdmprinter.def.json").symlink_to(real)
        with self.assertRaises(WorkerError):
            build_cura_staging_manifest(
                self.root, version="5.14.0", machine_id="creality_ender3")

    def test_malformed_version_and_machine_rejected(self):
        for version, machine in (("latest", "creality_ender3"),
                                 ("5.14.0", "../creality_base"),
                                 ("5.14.0-beta", "creality_ender3")):
            with self.subTest(version=version, machine=machine):
                with self.assertRaises(WorkerError):
                    build_cura_staging_manifest(self.root, version=version, machine_id=machine)

    def test_missing_or_circular_parents_rejected(self):
        self._write("creality_base", {"version": 2, "name": "Creality",
                                      "inherits": "missing"})
        with self.assertRaises(WorkerError):
            build_cura_staging_manifest(
                self.root, version="5.14.0", machine_id="creality_ender3")
        self._write("creality_base", {"version": 2, "name": "Creality",
                                      "inherits": "creality_ender3"})
        with self.assertRaises(WorkerError):
            build_cura_staging_manifest(
                self.root, version="5.14.0", machine_id="creality_ender3")

    def test_tampered_schema_and_duplicate_json_rejected(self):
        (self.defs / "fdmprinter.def.json").write_bytes(
            b'{"version":2,"name":"Base","name":"Injected"}')
        with self.assertRaises(WorkerError):
            build_cura_staging_manifest(
                self.root, version="5.14.0", machine_id="creality_ender3")
