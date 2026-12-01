"""Check physical native 3MF facet locations, not just existence of paint flags.

The unchanged official Elegoo 1.5.3.5 SeamPlacer reads these native facet
triangles with its object transform. A wrong source face or misleading paint
state must be caught before attributing missing native seams to upstream.
"""
import io
import zipfile
from defusedxml import ElementTree as ET
from django.test import SimpleTestCase

from scripts.build_snapmaker_semantic_fixture import make


NS = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"


class ElegooSeamFacetGeometryTests(SimpleTestCase):
    def test_all_four_native_mask_faces_reach_world_expected_surface(self):
        for face, axis, expected in (
            ("left", "x", 100.0), ("right", "x", 120.0),
            ("front", "y", 100.0), ("back", "y", 120.0),
        ):
            with self.subTest(face=face):
                archive, _source = make(
                    "seam", preserve_native_placement=True,
                    full_facet=True, seam_face=face, return_source=True)
                with zipfile.ZipFile(io.BytesIO(archive)) as z:
                    tree = ET.fromstring(z.read("3D/3dmodel.model"))
                vertices = tree.findall(f".//{NS}vertex")
                triangles = tree.findall(f".//{NS}triangle")
                painted = [tri for tri in triangles
                           if tri.get("paint_seam") == "4"]
                self.assertGreaterEqual(len(painted), 2)
                self.assertLess(len(painted), len(triangles))
                for triangle in painted:
                    for key in ("v1", "v2", "v3"):
                        point = vertices[int(triangle.get(key))]
                        self.assertAlmostEqual(
                            float(point.get(axis)), expected, places=4)
