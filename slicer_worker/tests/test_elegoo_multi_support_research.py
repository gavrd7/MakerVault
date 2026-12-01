"""Fail-closed command boundary for the offline-only Elegoo two-object probe."""
import json
import os
from pathlib import Path
import tempfile
import unittest

from scripts.probe_elegoo_multi_support import multi_support_project
from slicer_worker.elegoo_multi_support_research import (
    validate_elegoo_multi_support_research)
from slicer_worker.orca_runner import orca_command
from slicer_worker.runner import WorkerError


class ElegooIsolatedMultiSupportRunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="elegoo-multi-support-test-")
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.binary = self.folder / "upstream-cli"
        self.binary.write_bytes(b"#!/bin/sh\nexit 0\n")
        os.chmod(self.binary, 0o700)
        self.project, _sources = multi_support_project()
        (self.folder / "input.3mf").write_bytes(self.project)
        for name in ("printer", "filament", "process"):
            (self.folder / (name + ".json")).write_text(
                json.dumps({"name": "offline-only"}), encoding="utf-8")

    def test_unmarked_multi_model_project_cannot_cross_normal_runner_boundary(self):
        with self.assertRaises(WorkerError):
            orca_command(self.binary, self.folder)

    def test_exact_marker_allows_only_research_project(self):
        self.assertEqual(
            validate_elegoo_multi_support_research(self.project)["native_objects"], 2)
        (self.folder / "elegoo-multi-support-research.marker").write_bytes(b"v1")
        command = orca_command(self.binary, self.folder)
        self.assertIn("--slice", command)
        self.assertIn("--arrange", command)

    def test_invalid_or_conflicting_marker_is_rejected(self):
        marker = self.folder / "elegoo-multi-support-research.marker"
        marker.write_bytes(b"unsafe")
        with self.assertRaises(WorkerError):
            orca_command(self.binary, self.folder)
        marker.write_bytes(b"v1")
        (self.folder / "snapmaker-runtime.marker").write_bytes(b"v1")
        with self.assertRaises(WorkerError):
            orca_command(self.binary, self.folder)

    def test_marker_cannot_admit_single_unpainted_project(self):
        from scripts.build_snapmaker_semantic_fixture import make
        normal = make("baseline", preserve_native_placement=True)
        (self.folder / "input.3mf").write_bytes(normal)
        (self.folder / "elegoo-multi-support-research.marker").write_bytes(b"v1")
        with self.assertRaises(WorkerError):
            orca_command(self.binary, self.folder)
