"""Prusa native model-local surface audit independent of printer fixture sizes."""
import unittest
from xml.etree import ElementTree as ET

try:
    from slicer_worker.prusa_material_validation import PAINT
    from slicer_worker.prusa_multi_surface import (
        inspect_multi_surface, classify_multi_surface, audit_multi_surface_counts)
    from slicer_worker.runner import WorkerError
    NATIVE_PRUSA_AVAILABLE=True
except ModuleNotFoundError as exc:
    if exc.name!="defusedxml":
        raise
    NATIVE_PRUSA_AVAILABLE=False


def _source():
    points=[
        (-10.,0.,0.),(-10.,8.,0.),(-10.,0.,8.),
        (10.,0.,0.),(10.,8.,0.),(10.,0.,8.),
        (0.,-10.,0.),(8.,-10.,0.),(0.,-10.,8.),
    ]
    faces=[]
    for offset,state in ((0,"8"),(3,"0C"),(6,None)):
        attrib={"v1":str(offset),"v2":str(offset+1),"v3":str(offset+2)}
        if state is not None:
            attrib[PAINT]=state
        faces.append(ET.Element("triangle",attrib))
    return faces,points


@unittest.skipUnless(NATIVE_PRUSA_AVAILABLE, "Prusa native XML dependency is not installed")
class NativeMultiSurfaceTests(unittest.TestCase):
    def test_disjoint_native_swatches_keep_distinct_tools(self):
        project=inspect_multi_surface(*_source(),(1,2))
        self.assertEqual(classify_multi_surface(project,(-10,2,2)),1)
        self.assertEqual(classify_multi_surface(project,(10,2,2)),2)
        self.assertEqual(classify_multi_surface(project,(2,-10,2)),0)
        self.assertIsNone(classify_multi_surface(project,(5,5,5)))

    def test_horizontal_top_colour_requires_top_solid_material_proof(self):
        faces,points=_source()
        wall_only=inspect_multi_surface(faces,points,(1,2))
        self.assertFalse(wall_only["top_tools"])
        points.extend(((0.,0.,10.),(10.,0.,10.),(0.,10.,10.)))
        faces.append(ET.Element("triangle",{
            "v1":"9","v2":"10","v3":"11",PAINT:"8"}))
        painted_top=inspect_multi_surface(faces,points,(1,2))
        self.assertEqual(painted_top["top_tools"],frozenset((1,)))

    def test_unselected_swatches_fail_closed(self):
        faces,points=_source()
        with self.assertRaises(WorkerError):
            inspect_multi_surface(faces,points,(1,3))
        faces[1].set(PAINT,"not-native")
        with self.assertRaises(WorkerError):
            inspect_multi_surface(faces,points,(1,2))

    def test_degenerate_native_faces_are_rejected(self):
        faces,points=_source()
        faces[1].set("v3","4")
        with self.assertRaises(WorkerError):
            inspect_multi_surface(faces,points,(1,2))

    def test_gcode_audit_refuses_missing_or_cross_tool_deposition(self):
        counts={t:{0:0,1:0,2:0} for t in (0,1,2)}
        counts[1][1]=35
        counts[2][2]=42
        audit_multi_surface_counts(counts,(1,2))
        counts[2][1]=5
        with self.assertRaises(WorkerError):
            audit_multi_surface_counts(counts,(1,2))
        counts[2][1]=0
        counts[1][1]=0
        with self.assertRaises(WorkerError):
            audit_multi_surface_counts(counts,(1,2))


if __name__=="__main__":
    unittest.main()
