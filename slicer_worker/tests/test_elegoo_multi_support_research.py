"""Fail-closed command boundary for the offline-only Elegoo two-object probe."""
import io
import json
import zipfile
import os
from pathlib import Path
import tempfile
import unittest

from slicer_worker.elegoo_multi_support_research import (
    validate_elegoo_multi_support_research)
from slicer_worker.orca_runner import orca_command
from slicer_worker.runner import WorkerError


def two_support_project(*, painted=True):
    """Self-contained worker-only 3MF fixture; never import backend/core here."""
    ns = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
    paint = ' paint_supports="4"' if painted else ''
    mesh = (
        '<mesh><vertices>'
        '<vertex x="0" y="0" z="0"/><vertex x="10" y="0" z="0"/>'
        '<vertex x="0" y="10" z="0"/></vertices><triangles>'
        f'<triangle v1="0" v2="1" v3="2"{paint}/>'
        '</triangles></mesh>')
    objects = ''.join(
        f'<object id="{idx}" type="model">{mesh}</object>'
        for idx in (1, 2) if painted or idx == 1)
    items = ''.join(
        f'<item objectid="{idx}" transform="1 0 0 0 1 0 0 0 1 {idx * 25} 0 0"/>'
        for idx in (1, 2) if painted or idx == 1)
    model = (f'<model xmlns="{ns}"><resources>{objects}</resources>'
             f'<build>{items}</build></model>')
    member_ids = (1, 2) if painted else (1,)
    config = '<config>' + ''.join(f'<object id="{idx}"/>' for idx in member_ids)
    config += '<plate><metadata key="plater_id" value="1"/>' + ''.join(
        '<model_instance>'
        f'<metadata key="object_id" value="{idx}"/>'
        '<metadata key="instance_id" value="0"/>'
        f'<metadata key="identify_id" value="{idx}"/>'
        '</model_instance>'
        for idx in member_ids) + '</plate></config>'
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("3D/3dmodel.model", model)
        archive.writestr("Metadata/model_settings.config", config)
        archive.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        archive.writestr("_rels/.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"/>')
    return buffer.getvalue()


class ElegooIsolatedMultiSupportRunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="elegoo-multi-support-test-")
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.binary = self.folder / "upstream-cli"
        self.binary.write_bytes(b"#!/bin/sh\nexit 0\n")
        os.chmod(self.binary, 0o700)
        self.project = two_support_project()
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
        normal = two_support_project(painted=False)
        (self.folder / "input.3mf").write_bytes(normal)
        (self.folder / "elegoo-multi-support-research.marker").write_bytes(b"v1")
        with self.assertRaises(WorkerError):
            orca_command(self.binary, self.folder)
