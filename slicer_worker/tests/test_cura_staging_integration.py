"""One-stage offline contract joining Cura manifests to native CLI admission.

An installed binary is not downloaded or executed by these tests.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
from hashlib import sha256
import json
import struct
import unittest

from slicer_worker.cura_manifest_builder import build_cura_staging_manifest
from slicer_worker.cura_runtime_manifest import read_staged_cura_runtime
from slicer_worker.cura_runner import cura_offline_command
from slicer_worker.runner import WorkerError


def _stl():
    return (
        b"\0" * 80 + struct.pack("<I", 1)
        + struct.pack("<12fH", 0, 0, 1, 0, 0, 0,
                      10, 0, 0, 0, 10, 0, 0)
    )


class CuraStagingIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.runtime = self.root / "runtime"
        self.definitions = self.runtime / "resources" / "definitions"
        self.definitions.mkdir(parents=True)
        self.binary = self.runtime / "CuraEngine"
        self.binary.write_bytes(b"fake signed executable fixture")
        self.binary.chmod(0o500)
        for name, data in {
            "fdmprinter": {"version": 2, "name": "FDM base"},
            "creality_base": {"version": 2, "name": "Creality base",
                              "inherits": "fdmprinter"},
            "creality_ender3": {"version": 2, "name": "Ender 3",
                                "inherits": "creality_base"},
        }.items():
            (self.definitions / (name + ".def.json")).write_text(json.dumps(data))
        self.scratch = self.root / "scratch"
        self.scratch.mkdir()
        (self.scratch / "input.stl").write_bytes(_stl())

    def test_generated_staging_contract_admits_exact_machine_tree(self):
        build_cura_staging_manifest(
            self.runtime, version="5.14.0", machine_id="creality_ender3",
        )
        runtime = read_staged_cura_runtime(self.runtime)
        argv = cura_offline_command(
            runtime.binary, self.scratch, runtime.resources,
            definition=runtime.machine_id + ".def.json",
            definition_sha256=runtime.definition_sha256,
            parent_hashes=runtime.parent_hashes,
            binary_sha256=runtime.binary_sha256,
            settings={"layer_height": 0.2, "machine_extruder_count": 1},
        )
        self.assertEqual(argv[0], str(self.binary))
        self.assertIn(str(self.definitions / "creality_ender3.def.json"), argv)
        self.assertIn("layer_height=0.2", argv)

    def test_modified_upstream_parent_blocks_runner(self):
        build_cura_staging_manifest(
            self.runtime, version="5.14.0", machine_id="creality_ender3",
        )
        runtime = read_staged_cura_runtime(self.runtime)
        (self.definitions / "creality_base.def.json").write_text(
            '{"version":2,"name":"Tampered vendor parent"}'
        )
        with self.assertRaises(WorkerError):
            cura_offline_command(
                runtime.binary, self.scratch, runtime.resources,
                definition="creality_ender3.def.json",
                definition_sha256=runtime.definition_sha256,
                parent_hashes=runtime.parent_hashes,
                binary_sha256=runtime.binary_sha256,
            )

    def test_changed_executable_blocks_runner(self):
        build_cura_staging_manifest(
            self.runtime, version="5.14.0", machine_id="creality_ender3",
        )
        runtime = read_staged_cura_runtime(self.runtime)
        # CuraEngine is 0500 by design; replace the staged file to model
        # a compromised install rather than assuming write permission.
        self.binary.unlink()
        self.binary.write_bytes(b"tampered binary")
        self.binary.chmod(0o500)
        with self.assertRaises(WorkerError):
            cura_offline_command(
                runtime.binary, self.scratch, runtime.resources,
                definition="creality_ender3.def.json",
                definition_sha256=runtime.definition_sha256,
                parent_hashes=runtime.parent_hashes,
                binary_sha256=runtime.binary_sha256,
            )
