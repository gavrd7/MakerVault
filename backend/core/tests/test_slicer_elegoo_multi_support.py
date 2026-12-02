"""Offline source admission for independent Elegoo painted support research."""
import io
import zipfile
from defusedxml import ElementTree as ET
from django.test import SimpleTestCase

from scripts.probe_elegoo_multi_support import multi_support_project
from slicer_worker.runner import WorkerError
from slicer_worker.three_mf_validation import validate_worker_3mf


class ElegooMultiSupportResearchTests(SimpleTestCase):
    def test_two_independent_model_support_regions_survive_common_3mf_export(self):
        project, sources = multi_support_project()
        self.assertEqual(len(sources), 2)
        self.assertNotEqual(sources[0][0]["instance_id"], sources[1][0]["instance_id"])
        self.assertEqual([row["x_mm"] for row, _raw in sources], [-42, 42])
        self.assertTrue(all((row.get("support_paint") or {}).get("regions")
                            for row, _raw in sources))
        with zipfile.ZipFile(io.BytesIO(project)) as archive:
            root = ET.fromstring(archive.read("3D/3dmodel.model"))
            objects = [node for node in root.iter() if node.tag.endswith("}object")]
            painted = [node for node in root.iter()
                       if node.tag.endswith("}triangle") and
                       "paint_supports" in node.attrib]
        self.assertEqual(len(objects), 2)
        self.assertGreaterEqual(len(painted), 4)
        validate_worker_3mf(project, snapmaker_single_material=True)
        from slicer_worker.elegoo_multi_support_research import (
            validate_elegoo_multi_support_research)
        proof = validate_elegoo_multi_support_research(project)
        self.assertEqual(proof["native_objects"], 2)
        with self.assertRaises(WorkerError):
            validate_worker_3mf(project)


class ElegooMultiSupportProductionContractTests(SimpleTestCase):
    def test_two_independent_manual_enforcers_are_admitted(self):
        from core.slicer_elegoo_combined import eligible_elegoo_multi_support
        _project, sources = multi_support_project()
        objects = [obj for obj, _raw in sources]
        self.assertTrue(eligible_elegoo_multi_support(
            objects, version="1.5.3.5", multimaterial=False))
        self.assertFalse(eligible_elegoo_multi_support(
            objects, version="1.5.3.4", multimaterial=False))
        self.assertFalse(eligible_elegoo_multi_support(
            objects, version="1.5.3.5", multimaterial=True))
        self.assertFalse(eligible_elegoo_multi_support(
            objects[:1], version="1.5.3.5", multimaterial=False))
        self.assertFalse(eligible_elegoo_multi_support(
            objects * 2, version="1.5.3.5", multimaterial=False))

    def test_unverified_mixed_channels_and_support_blockers_remain_unqualified(self):
        from core.slicer_elegoo_combined import eligible_elegoo_multi_support
        _project, sources = multi_support_project()
        objects = [obj for obj, _raw in sources]
        for changed in (
            {"colour_paint": {"version": 2, "regions": [{"slot": 0}]}},
            {"seam_paint": {"version": 2, "regions": [{"slot": 0}]}},
            {"fuzzy_skin_paint": {"version": 2, "regions": [{"slot": 0}]}},
            {"variable_layer_profile": {"bands": [{"from_mm": 0}]}},
            {"modifier_volumes": [{"kind": "negative"}]},
            {"process_overrides": {"wall_loops": 3}},
            {"rotation_deg": 90},
            {"z_mm": 1},
            {"scale_percent": 110},
            {"support_paint": {"version": 2,
                               "regions": [{"slot": 1, "patches": []}]}},
            {"support_paint": {"version": 2, "regions": []}},
        ):
            with self.subTest(change=changed):
                altered = [{**objects[0], **changed}, objects[1]]
                self.assertFalse(eligible_elegoo_multi_support(
                    altered, version="1.5.3.5", multimaterial=False))

    def test_two_source_support_columns_must_not_cross_credit_each_other(self):
        from core.slicer_snapmaker_semantic_exclusivity import (
            validate_separate_semantic_targets)
        _project, sources = multi_support_project()
        self.assertTrue(validate_separate_semantic_targets(
            sources, bed_width=220, bed_depth=220))
        overlapping = [sources[0], (
            {**sources[1][0], "x_mm": sources[0][0]["x_mm"]},
            sources[1][1])]
        with self.assertRaisesRegex(ValueError, "overlap"):
            validate_separate_semantic_targets(
                overlapping, bed_width=220, bed_depth=220)

    def test_worker_real_two_object_3mf_accepts_only_signed_contract(self):
        import base64
        import uuid
        from slicer_worker.service import _decode_payload
        from core.slicer_elegoo_combined import eligible_elegoo_multi_support
        project, sources = multi_support_project()
        self.assertTrue(eligible_elegoo_multi_support(
            [row for row, _raw in sources],
            version="1.5.3.5", multimaterial=False))
        encode = lambda raw: base64.b64encode(raw).decode("ascii")
        request = {
            "job_id": str(uuid.uuid4()), "engine": "elegooslicer",
            "engine_version": "1.5.3.5", "model_format": "3mf",
            "model": encode(project),
            "printer_profile": encode(b'{"support_mms":"1"}'),
            "filament_profile": encode(b'{"filament_diameter":["1.75"]}'),
            "process_profile": encode(b'{"support_type":"normal(manual)","enable_support":"1"}'),
            "elegoo_multi_support_project": True,
        }
        decoded = _decode_payload(request)
        self.assertTrue(decoded["elegoo_multi_support_project"])
        for mutation in (
            {"engine_version": "1.5.3.4"}, {"engine": "orcaslicer"},
            {"elegoo_multi_support_project": False},
            {"elegoo_colour_support_project": True},
            {"filament_profiles": [request["filament_profile"]] * 2},
            {"process_profile": encode(b'{"enable_support":"1","support_type":"normal(auto)"}')},
            {"process_profile": encode(b'{"enable_support":"0","support_type":"normal(manual)"}')},
        ):
            with self.subTest(mutation=mutation), self.assertRaises(WorkerError):
                _decode_payload({**request, **mutation})
        with self.assertRaises(WorkerError):
            _decode_payload({key: val for key, val in request.items()
                             if key != "elegoo_multi_support_project"})
