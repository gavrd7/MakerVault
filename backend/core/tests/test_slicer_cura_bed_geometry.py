"""Cura decorative 3MF/OBJ bed geometry inspection (never render here)."""
from io import BytesIO
from zipfile import ZipFile, ZIP_DEFLATED
import struct

from django.test import SimpleTestCase

from core.slicer_cura_bed_geometry import inspect_cura_bed_mesh
from core.slicer_mesh import MeshInspectionError


_MODEL = (
    b'<?xml version="1.0" encoding="UTF-8"?>'
    b'<model xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">'
    b'<resources><object id="1" type="model"><mesh>'
    b'<vertices><vertex x="0" y="0" z="0"/><vertex x="10" y="0" z="0"/>'
    b'<vertex x="0" y="10" z="0"/></vertices>'
    b'<triangles><triangle v1="0" v2="1" v3="2"/></triangles>'
    b'</mesh></object></resources><build><item objectid="1"/></build></model>'
)


def make_3mf(model=_MODEL, *, member="3D/3dmodel.model"):
    output = BytesIO()
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr(member, model)
        archive.writestr("[Content_Types].xml", b'<Types/>')
    return output.getvalue()


class CuraBedGeometryTests(SimpleTestCase):
    def test_official_style_obj_vertex_faces(self):
        result = inspect_cura_bed_mesh(
            "FelixPro2_platform.obj",
            b"v 0 0 0\nv 10 0 0\nv 0 10 0\nf 1 2 3\n",
        )
        self.assertEqual(result, {"format": "obj", "vertices": 3, "faces": 1})

    def test_official_style_3mf_archive(self):
        result = inspect_cura_bed_mesh("Atom 3 bed.3mf", make_3mf())
        self.assertEqual(result, {"format": "3mf", "vertices": 3, "faces": 1})

    def test_native_binary_stl(self):
        triangle = (
            b"\0" * 80 + struct.pack("<I", 1)
            + struct.pack("<12fH", 0, 0, 1, 0, 0, 0,
                          10, 0, 0, 0, 10, 0, 0)
        )
        result = inspect_cura_bed_mesh("SH65_platform.STL", triangle)
        self.assertEqual(result["format"], "stl")
        self.assertEqual(result["faces"], 1)

    def test_obj_rejects_nonfinite_or_unresolved_vertices(self):
        for data in (
            b"v NaN 0 0\nv 10 0 0\nv 0 10 0\nf 1 2 3\n",
            b"v 0 0 0\nf 1 2 9\n",
            b"v 0 0 0\n",
        ):
            with self.subTest(data=data), self.assertRaises(MeshInspectionError):
                inspect_cura_bed_mesh("plate.obj", data)

    def test_3mf_rejects_archive_traversal_and_bad_triangle_index(self):
        with self.assertRaises(MeshInspectionError):
            inspect_cura_bed_mesh(
                "plate.3mf", make_3mf(member="../3D/3dmodel.model"),
            )
        invalid = _MODEL.replace(b'v3="2"', b'v3="200"')
        with self.assertRaises(MeshInspectionError):
            inspect_cura_bed_mesh("plate.3mf", make_3mf(model=invalid))

    def test_xml_entities_and_unknown_mesh_types_rejected(self):
        payload = (b'<!DOCTYPE model [<!ENTITY e SYSTEM "file:///etc/passwd">]>'
                   + _MODEL.replace(b'<?xml version="1.0" encoding="UTF-8"?>', b""))
        with self.assertRaises(Exception):
            inspect_cura_bed_mesh("plate.3mf", make_3mf(model=payload))
        with self.assertRaises(MeshInspectionError):
            inspect_cura_bed_mesh("plate.gcode", b"G1 X10 E1\n")

    def test_second_3mf_mesh_cannot_reference_first_mesh_vertices(self):
        # Global vertex counts are not valid 3MF local mesh indices.
        second = (
            b'<object id="2" type="model"><mesh><vertices>'
            b'<vertex x="0" y="0" z="0"/></vertices>'
            b'<triangles><triangle v1="0" v2="1" v3="2"/></triangles>'
            b'</mesh></object>'
        )
        invalid = _MODEL.replace(b'</resources>', second + b'</resources>')
        with self.assertRaises(MeshInspectionError):
            inspect_cura_bed_mesh("bed.3mf", make_3mf(invalid))

    def test_valid_independent_3mf_mesh_indices(self):
        second = (
            b'<object id="2" type="model"><mesh><vertices>'
            b'<vertex x="0" y="0" z="0"/>'
            b'<vertex x="5" y="0" z="0"/>'
            b'<vertex x="0" y="5" z="0"/>'
            b'</vertices><triangles><triangle v1="0" v2="1" v3="2"/>'
            b'</triangles></mesh></object>'
        )
        valid = _MODEL.replace(b'</resources>', second + b'</resources>')
        result = inspect_cura_bed_mesh("bed.3mf", make_3mf(valid))
        self.assertEqual(result["vertices"], 6)
        self.assertEqual(result["faces"], 2)
