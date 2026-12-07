"""Cura machine ancestry is derived from sealed resource bytes, not a client preset."""
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from slicer_worker import cura_machine_profile as tested
from slicer_worker.cura_runtime_manifest import CuraStagingRuntime
from slicer_worker.runner import WorkerError


class CuraMachineProfileTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "5.14.0"
        self.definitions = self.root / "resources" / "definitions"
        self.definitions.mkdir(parents=True)
        self.records = {}
        self.add("fdmprinter", {"version": 2, "name": "FDM Base"})
        self.add("creality_base", {"version": 2, "name": "Creality base",
                                   "inherits": "fdmprinter"})
        self.add("creality_ender3", {"version": 2, "name": "Ender-3",
                                    "inherits": "creality_base"})
        self.add("anycubic_kobra", {"version": 2, "name": "Kobra",
                                    "inherits": "fdmprinter"})
        self.runtime = CuraStagingRuntime(
            version="5.14.0", binary=self.root / "CuraEngine",
            binary_sha256="a" * 64, resources=self.root / "resources",
            machine_id="fdmprinter",
            definition_sha256=self.records["definitions/fdmprinter.def.json"],
            parent_hashes={}, source="Ultimaker/Cura", source_tag="5.14.0",
        )

    def add(self, name, value):
        raw = json.dumps(value).encode()
        (self.definitions / (name + ".def.json")).write_bytes(raw)
        self.records["definitions/" + name + ".def.json"] = sha256(raw).hexdigest()

    def derive(self, name):
        with patch.object(tested, "read_staged_cura_runtime", return_value=self.runtime):
            with patch.object(tested, "read_cura_resource_manifest",
                              return_value=self.records.copy()):
                return tested.derive_cura_machine_contract(self.root, name)

    def test_cross_brand_machine_contracts_are_immutable_and_independent(self):
        original = self.runtime
        creality = self.derive("creality_ender3")
        anycubic = self.derive("anycubic_kobra")
        self.assertEqual(original.machine_id, "fdmprinter")
        self.assertEqual(creality.machine_id, "creality_ender3")
        self.assertEqual(anycubic.machine_id, "anycubic_kobra")
        self.assertEqual(set(creality.parent_hashes), {
            "creality_base.def.json", "fdmprinter.def.json",
        })
        self.assertEqual(set(anycubic.parent_hashes), {"fdmprinter.def.json"})
        self.assertEqual(creality.version, original.version)
        self.assertEqual(creality.binary_sha256, original.binary_sha256)
        self.assertFalse((self.root / "runtime-manifests").exists())

    def test_changed_machine_or_parent_is_rejected(self):
        self.add("creality_base", {"version": 2, "name": "Changed base"})
        # Keep the old signed index. No machine can silently use modified bytes.
        self.records["definitions/creality_base.def.json"] = "0" * 64
        with self.assertRaises(WorkerError):
            self.derive("creality_ender3")

    def test_unsigned_or_invalid_machine_is_refused(self):
        for name in ("../fdmprinter", "missing", "file/other", "a" * 150):
            with self.subTest(name=name), self.assertRaises(WorkerError):
                self.derive(name)
        self.add("bad_parent", {"version": 2, "name": "Test",
                                "inherits": "unknown_parent"})
        with self.assertRaises(WorkerError):
            self.derive("bad_parent")

    def test_circular_and_duplicate_definitions_fail_closed(self):
        self.add("creality_base", {"version": 2, "name": "Cycle",
                                   "inherits": "creality_ender3"})
        with self.assertRaises(WorkerError):
            self.derive("creality_ender3")
        raw = b'{"version":2,"name":"A","name":"B"}'
        (self.definitions / "creality_ender3.def.json").write_bytes(raw)
        self.records["definitions/creality_ender3.def.json"] = sha256(raw).hexdigest()
        with self.assertRaises(WorkerError):
            self.derive("creality_ender3")

    def test_symlinked_machine_definition_not_accepted(self):
        path = self.definitions / "creality_ender3.def.json"
        path.unlink()
        path.symlink_to(self.definitions / "anycubic_kobra.def.json")
        with self.assertRaises(WorkerError):
            self.derive("creality_ender3")
