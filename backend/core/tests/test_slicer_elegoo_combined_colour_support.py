"""Combined native CANVAS mask exporter uses MakerVault's shared 3MF dialect."""
import io
import zipfile
from defusedxml import ElementTree as ET

from django.test import SimpleTestCase

from scripts.probe_elegoo_combined_colour_support import combined_project
from slicer_worker.three_mf_validation import validate_worker_3mf


class NativeElegooCombinedPaintProjectTests(SimpleTestCase):
    def test_original_native_support_and_colour_facets_share_one_project(self):
        archive, source = combined_project()
        from slicer_worker.runner import WorkerError
        with self.assertRaises(WorkerError):
            validate_worker_3mf(archive, native_tool_count=2)
        validate_worker_3mf(
            archive, native_tool_count=2,
            allow_elegoo_research_colour_support=True)
        self.assertEqual(len(source), 2)
        self.assertTrue((source[0]["support_paint"] or {}).get("regions"))
        self.assertTrue((source[0]["colour_paint"] or {}).get("regions"))
        with zipfile.ZipFile(io.BytesIO(archive)) as project:
            root = ET.fromstring(project.read("3D/3dmodel.model"))
        triangles = [node for node in root.iter()
                     if node.tag.endswith("}triangle")]
        self.assertGreater(len(triangles), 20)
        self.assertTrue(any("paint_color" in node.attrib for node in triangles))
        self.assertTrue(any("paint_supports" in node.attrib for node in triangles))
        self.assertTrue(all(
            node.attrib.get("paint_color") != ""
            for node in triangles if "paint_color" in node.attrib))
