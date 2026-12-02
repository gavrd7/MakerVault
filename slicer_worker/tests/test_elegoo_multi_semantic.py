"""Exact independent Elegoo semantic 3MF and authenticated worker contract."""
import base64
import json
import uuid
from unittest import TestCase
from unittest.mock import patch

from slicer_worker.elegoo_multi_semantic_validation import validate_elegoo_multi_semantic_3mf
from slicer_worker.runner import WorkerError
from slicer_worker.service import _decode_payload


def fixture(kinds):
    """Small independent painted meshes, without backend/Django dependencies."""
    import io
    import zipfile
    from xml.etree import ElementTree as ET
    from slicer_worker.three_mf_validation import CORE_NS
    tags = {"seam": "paint_seam", "fuzzy": "paint_fuzzy_skin",
            "support": "paint_supports"}
    ET.register_namespace("", CORE_NS)
    root = ET.Element("{%s}model" % CORE_NS, {"unit": "millimeter"})
    resources = ET.SubElement(root, "{%s}resources" % CORE_NS)
    build = ET.SubElement(root, "{%s}build" % CORE_NS)
    for index, kind in enumerate(kinds):
        element = ET.SubElement(resources, "{%s}object" % CORE_NS,
                                {"id": str(index + 1), "type": "model"})
        mesh = ET.SubElement(element, "{%s}mesh" % CORE_NS)
        vertices = ET.SubElement(mesh, "{%s}vertices" % CORE_NS)
        for x, y, z in ((0, 0, 0), (10, 0, 0), (0, 10, 0), (0, 0, 10)):
            ET.SubElement(vertices, "{%s}vertex" % CORE_NS,
                          {"x": str(x), "y": str(y), "z": str(z)})
        triangles = ET.SubElement(mesh, "{%s}triangles" % CORE_NS)
        ET.SubElement(triangles, "{%s}triangle" % CORE_NS,
                      {"v1": "0", "v2": "1", "v3": "2", tags[kind]: "4"})
        ET.SubElement(triangles, "{%s}triangle" % CORE_NS,
                      {"v1": "0", "v2": "1", "v3": "3"})
        ET.SubElement(build, "{%s}item" % CORE_NS,
                      {"objectid": str(index + 1),
                       "transform": "1 0 0 0 1 0 0 0 1 %s 110 0" % (60 + 80 * index)})
    memory = io.BytesIO()
    with zipfile.ZipFile(memory, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("3D/3dmodel.model", ET.tostring(root, encoding="utf-8"))
    return memory.getvalue()

def request(raw, *, support=False):
    enc = lambda data: base64.b64encode(data).decode()
    filament = enc(b'{"filament_diameter":["1.75"]}')
    process = b'{"enable_support":"1","support_type":"normal(manual)"}' if support else b'{}'
    return {
        "job_id": str(uuid.uuid4()), "engine": "elegooslicer",
        "engine_version": "1.5.3.5", "model_format": "3mf",
        "model": enc(raw), "printer_profile": enc(b'{"support_mms":"1"}'),
        "filament_profile": filament, "process_profile": enc(process),
        "elegoo_multi_semantic_project": True,
    }


class ElegooIndependentPaintContractTests(TestCase):
    def test_exact_source_pair_and_triple_combinations_are_admitted(self):
        for kinds in (("seam", "seam"), ("fuzzy", "fuzzy"),
                      ("support", "seam"), ("seam", "support"),
                      ("seam", "support", "fuzzy")):
            with self.subTest(kinds=kinds):
                archive = fixture(kinds)
                qualified = validate_elegoo_multi_semantic_3mf(archive)
                self.assertEqual(len(qualified), len(kinds))
                with patch("slicer_worker.service.validate_worker_3mf") as validator:
                    decoded = _decode_payload(request(
                        archive, support="support" in kinds))
                self.assertTrue(decoded["elegoo_multi_semantic_project"])
                validator.assert_called_once_with(
                    archive, native_tool_count=None, snapmaker_single_material=True)

    def test_single_source_and_unqualified_pair_do_not_enable_contract(self):
        for kinds in (("support", "support"), ("fuzzy", "seam"),
                      ("support", "seam", "fuzzy"),
                      ("fuzzy", "support", "seam"),
                      ("seam", "support", "support")):
            with self.subTest(kinds=kinds), self.assertRaises(WorkerError):
                validate_elegoo_multi_semantic_3mf(fixture(kinds))
        archive = fixture(("seam",))
        with self.assertRaises(WorkerError):
            validate_elegoo_multi_semantic_3mf(archive)

    def test_signed_worker_rejects_wrong_version_forged_flags_and_palette(self):
        correct = request(fixture(("seam", "seam")))
        for changes in ({"engine_version": "1.5.3.4"},
                        {"engine": "orcaslicer"},
                        {"elegoo_multi_semantic_project": False},
                        {"elegoo_multi_semantic_project": 1},
                        {"filament_profiles": [correct["filament_profile"]] * 2},
                        {"native_modifier_project": True},
                        {"elegoo_multi_support_project": True}):
            with self.subTest(changes=changes), self.assertRaises(WorkerError):
                _decode_payload({**correct, **changes})

    def test_common_archive_validation_runs_before_custom_facet_validation(self):
        from unittest.mock import Mock
        original = request(fixture(("seam", "support", "fuzzy")), support=True)
        with patch("slicer_worker.service.validate_worker_3mf",
                   side_effect=WorkerError("3MF input exceeds worker limits.")) as common, patch(
                   "slicer_worker.elegoo_multi_semantic_validation.validate_elegoo_multi_semantic_3mf"
                   ) as exact:
            with self.assertRaisesRegex(WorkerError, "exceeds worker limits"):
                _decode_payload(original)
            common.assert_called_once()
            exact.assert_not_called()

    def test_support_requires_native_manual_mode(self):
        for kinds in (("support", "seam"), ("seam", "support", "fuzzy")):
            original = request(fixture(kinds), support=True)
            with patch("slicer_worker.service.validate_worker_3mf") as validator:
                self.assertTrue(_decode_payload(original)["elegoo_multi_semantic_project"])
                validator.assert_called_once()
        original = request(fixture(("seam", "support", "fuzzy")), support=True)
        for process in (b'{}', b'{"enable_support":"0","support_type":"normal(manual)"}',
                        b'{"enable_support":"1","support_type":"normal(auto)"}'):
            with self.subTest(process=process), patch(
                    "slicer_worker.service.validate_worker_3mf") as common:
                with self.assertRaisesRegex(WorkerError, "manual-support process"):
                    _decode_payload({**original, "process_profile":
                        base64.b64encode(process).decode()})
                common.assert_called_once()
