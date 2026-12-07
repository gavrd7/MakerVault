"""Staging Cura runtime manifest identity and path tests."""
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from slicer_worker.cura_runtime_manifest import read_staged_cura_runtime
from slicer_worker.runner import WorkerError


class CuraRuntimeManifestTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.resources = self.root / "resources"
        (self.resources / "definitions").mkdir(parents=True)
        self.binary = self.root / "CuraEngine"
        self.binary.write_bytes(b"staging test executable")
        self.definition = self.resources / "definitions" / "printer.def.json"
        self.definition.write_bytes(b'{"version":2,"name":"Printer"}')
        self.manifest = {
            "schema_version": 1,
            "version": "5.14.0",
            "source": "Ultimaker/Cura",
            "source_tag": "5.14.0",
            "engine_path": "CuraEngine",
            "engine_sha256": sha256(self.binary.read_bytes()).hexdigest(),
            "resource_root": "resources",
            "machine_definition": "printer",
            "definition_sha256": sha256(self.definition.read_bytes()).hexdigest(),
            "parent_hashes": {},
        }

    def _read(self, manifest=None):
        (self.root / "runtime-manifest.json").write_text(
            json.dumps(self.manifest if manifest is None else manifest)
        )
        return read_staged_cura_runtime(self.root)

    def test_immutable_staging_contract(self):
        candidate = self._read()
        self.assertEqual(candidate.binary, self.binary)
        self.assertEqual(candidate.version, "5.14.0")
        self.assertEqual(candidate.machine_id, "printer")
        self.assertEqual(candidate.source, "Ultimaker/Cura")

    def test_unmatched_source_or_tag_fail_closed(self):
        for changes in ({"source": "Untrusted/Cura"},
                        {"source_tag": "5.13.0"},
                        {"engine_path": "../other"},
                        {"resource_root": "../resources"},
                        {"version": "5.14.0-beta.1"},
                        {"engine_sha256": "a" * 63}):
            with self.subTest(changes=changes), self.assertRaises(WorkerError):
                self._read({**self.manifest, **changes})

    def test_additional_unreviewed_fields_rejected(self):
        with self.assertRaises(WorkerError):
            self._read({**self.manifest, "download_url": "https://example.invalid/evil"})

    def test_manifest_symlink_rejected(self):
        other = self.root / "other.json"
        other.write_text(json.dumps(self.manifest))
        (self.root / "runtime-manifest.json").symlink_to(other)
        with self.assertRaises(WorkerError):
            read_staged_cura_runtime(self.root)

    def test_parent_digest_format_rejected(self):
        with self.assertRaises(WorkerError):
            self._read({**self.manifest,
                        "parent_hashes": {"../fdmprinter.def.json": "a" * 64}})
