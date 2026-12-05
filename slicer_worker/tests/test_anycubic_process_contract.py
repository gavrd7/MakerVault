"""Worker rejects validated native 3MF paint if its CLI process disables it."""
import io
import json
from pathlib import Path
import runpy
import sys
from unittest import TestCase
from unittest.mock import patch
import zipfile
from xml.etree import ElementTree as ET

from slicer_worker.anycubic_process_contract import validate_anycubic_semantic_process
from slicer_worker.tests.test_anycubic_native_project import fixture
from slicer_worker.runner import WorkerError

NS = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"


def painted_project(*, support=None, seam=None, fuzzy=None):
    with zipfile.ZipFile(io.BytesIO(fixture(painted=True))) as archive:
        members = {name: archive.read(name) for name in archive.namelist()}
    root = ET.fromstring(members["3D/3dmodel.model"])
    for triangle in root.iter(NS + "triangle"):
        if support is not None:
            triangle.set("paint_supports", support)
        if seam is not None:
            triangle.set("paint_seam", seam)
        if fuzzy is not None:
            triangle.set("paint_fuzzy_skin", fuzzy)
    members["3D/3dmodel.model"] = ET.tostring(root)
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return stream.getvalue()


class AnycubicSemanticProcessWorkerContract(TestCase):
    def test_all_three_native_channels_require_enabled_process_modes(self):
        source = painted_project(support="4", seam="4", fuzzy="4")
        correct = {
            "enable_support": "1", "support_type": "normal(manual)",
            "seam_position": "random", "fuzzy_skin": "none",
            "fuzzy_skin_point_distance": "0.5",
            "fuzzy_skin_thickness": "0.25",
        }
        passed = validate_anycubic_semantic_process(
            source, json.dumps(correct).encode())
        self.assertEqual(set(passed["native_semantic_channels"]), {
            "paint_supports", "paint_seam", "paint_fuzzy_skin"})
        self.assertFalse(passed["physical_print_qualified"])
        for key, bad in (
            ("enable_support", "0"), ("support_type", "normal(auto)"),
            ("seam_position", "aligned"), ("fuzzy_skin", "disabled_fuzzy"),
            ("fuzzy_skin_point_distance", "1.0"),
            ("fuzzy_skin_thickness", "0.1"),
        ):
            with self.subTest(setting=key), self.assertRaises(WorkerError):
                validate_anycubic_semantic_process(
                    source, json.dumps({**correct, key: bad}).encode())

    def test_support_blocker_requires_native_automatic_mode(self):
        source = painted_project(support="8")
        result = validate_anycubic_semantic_process(
            source, b'{"enable_support":"1","support_type":"normal(auto)"}')
        self.assertEqual(result["native_semantic_channels"], ("paint_supports",))
        with self.assertRaisesRegex(WorkerError, "support process"):
            validate_anycubic_semantic_process(
                source, b'{"enable_support":"1","support_type":"normal(manual)"}')

    def test_unpainted_project_preserves_arbitrary_selected_process(self):
        self.assertEqual(
            validate_anycubic_semantic_process(fixture(), b'{"name":"Native"}')
            ["native_semantic_channels"], ())
        with self.assertRaises(WorkerError):
            validate_anycubic_semantic_process(
                painted_project(seam="4"), b'{"seam_position":"aligned"}')
        with self.assertRaises(WorkerError):
            validate_anycubic_semantic_process(b"not a 3mf", b"{}")

    def test_two_model_independent_support_requires_exact_native_shape(self):
        script = Path(__file__).resolve().parents[2] / "scripts"
        with patch.object(sys, "path", [str(script), *sys.path]):
            two_painted_support_models_project = runpy.run_path(
                str(script / "probe_anycubic_kobra_x_3mf.py"))[
                    "two_painted_support_models_project"]
        process = {"enable_support": "1", "support_type": "normal(manual)",
                   "support_on_build_plate_only": "0"}
        for first, second in ((True, False), (False, True), (True, True)):
            project = two_painted_support_models_project(
                enforcer=first, second_enforcer=second)
            self.assertEqual(validate_anycubic_semantic_process(
                project, json.dumps(process).encode(), native_tool_count=4)
                ["native_semantic_channels"], ("paint_supports",))
            self.assertTrue(validate_anycubic_semantic_process(
                project, json.dumps(process).encode(), native_tool_count=4, version="2.0.0.8")
                ["independent_support_models"])
            for kwargs in ({"native_tool_count": 3},):
                with self.assertRaises(WorkerError):
                    validate_anycubic_semantic_process(
                        project, json.dumps(process).encode(), **kwargs)
            with self.assertRaises(WorkerError):
                validate_anycubic_semantic_process(
                    project, json.dumps({**process, "support_on_build_plate_only": "1"}).encode(),
                    native_tool_count=4)
