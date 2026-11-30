"""Snapmaker semantic combination research must retain separate source facets."""
import io
import zipfile
from unittest import TestCase
from defusedxml import ElementTree as ET

from scripts.build_snapmaker_semantic_fixture import make
from slicer_worker.three_mf_validation import validate_worker_3mf


class SnapmakerSemanticCombinationResearchTests(TestCase):
    def test_native_support_and_fuzzy_masks_occupy_disjoint_source_facets(self):
        archive = make("support-fuzzy", preserve_native_placement=True)
        self.assertTrue(validate_worker_3mf(archive))
        with zipfile.ZipFile(io.BytesIO(archive)) as package:
            root = ET.fromstring(package.read("3D/3dmodel.model"))
        triangle_nodes = [node for node in root.iter() if node.tag.endswith("}triangle")]
        supports={i for i,tri in enumerate(triangle_nodes) if "paint_supports" in tri.attrib}
        fuzzy={i for i,tri in enumerate(triangle_nodes) if "paint_fuzzy_skin" in tri.attrib}
        self.assertGreaterEqual(len(supports),2)
        self.assertGreaterEqual(len(fuzzy),2)
        self.assertFalse(supports & fuzzy)
        self.assertFalse(any("paint_color" in tri.attrib for tri in triangle_nodes))

    def test_research_fixture_does_not_require_unverified_production_gate(self):
        archive, (item, original) = make(
            "support-fuzzy",preserve_native_placement=True,return_source=True)
        self.assertTrue(original.startswith(b"MakerVault native U1"))
        self.assertIn("support_paint",item)
        self.assertIn("fuzzy_skin_paint",item)
        self.assertTrue(validate_worker_3mf(archive))
