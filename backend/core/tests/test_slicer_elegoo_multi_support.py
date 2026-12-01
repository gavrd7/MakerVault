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
