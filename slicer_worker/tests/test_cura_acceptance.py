"""The staged real-binary acceptance command cannot enable the worker service."""
from pathlib import Path
from unittest.mock import patch
import unittest

from slicer_worker.cura_acceptance import run_staged_acceptance
from slicer_worker.cura_runtime_manifest import CuraStagingRuntime


class CuraAcceptanceTests(unittest.TestCase):
    @patch("slicer_worker.cura_acceptance.run_cura_offline")
    @patch("slicer_worker.cura_acceptance.read_staged_cura_runtime")
    def test_staged_contract_supplies_all_pinned_runtime_fields(self, reader, run):
        reader.return_value = CuraStagingRuntime(
            version="5.14.0", binary=Path("/staging/CuraEngine"),
            binary_sha256="a" * 64, resources=Path("/staging/resources"),
            machine_id="printer", definition_sha256="b" * 64,
            parent_hashes={"fdmprinter.def.json": "c" * 64},
            source="Ultimaker/Cura", source_tag="5.14.0",
        )
        run.return_value = {
            "status": "completed", "bytes": 500,
            "audit": {"motion_lines": 10, "candidate_extrusions": 5},
        }
        result = run_staged_acceptance("/staging", "/scratch")
        self.assertTrue(result["candidate_only"])
        self.assertEqual(result["version"], "5.14.0")
        self.assertEqual(result["audit"]["candidate_extrusions"], 5)
        options = run.call_args.kwargs
        self.assertEqual(options["definition"], "printer.def.json")
        self.assertEqual(options["parent_hashes"], {"fdmprinter.def.json": "c" * 64})
        self.assertEqual(options["binary_sha256"], "a" * 64)
        self.assertEqual(options["definition_sha256"], "b" * 64)
        self.assertEqual(options["settings"]["machine_extruder_count"], 1)
