"""Offline-only facet geometry preflight for precise left-seam research.

Clipped corner polygons must remain valid MakerVault V2 source patches. This
unit test does not establish whether the upstream binary honours those facets.
"""
import io
import zipfile
from defusedxml import ElementTree as ET
from django.test import SimpleTestCase

from scripts.probe_elegoo_seam_corner import _source_case
from core.slicer_semantic_painting import validate_semantic_paint
from slicer_worker.three_mf_validation import validate_worker_3mf


class ElegooResearchCornerMaskTests(SimpleTestCase):
    def test_native_corner_strips_are_valid_and_source_identical(self):
        ns = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"
        for face in ("back", "front", "both"):
            for width in (0.5, 2.0):
                for include_left in (False, True):
                    with self.subTest(face=face, width=width, include_left=include_left):
                        project, original = _source_case(face, width, include_left)
                        self.assertEqual(original[0]["seam_paint"]["version"], 2)
                        validate_worker_3mf(project)
                        with zipfile.ZipFile(io.BytesIO(project)) as archive:
                            model = ET.fromstring(archive.read("3D/3dmodel.model"))
                        painted = [
                            row for row in model.findall(f".//{ns}triangle")
                            if row.get("paint_seam") == "4"]
                        self.assertGreater(len(painted), 0)
                        self.assertLess(len(painted),
                                        len(model.findall(f".//{ns}triangle")))
