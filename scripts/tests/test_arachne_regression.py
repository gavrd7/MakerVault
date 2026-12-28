import collections
import json
from pathlib import Path
import struct
import tempfile
import unittest

from scripts import arachne_regression as a


class FixtureTests(unittest.TestCase):
    def test_deterministic_binary_stl_closed_oriented_manifold(self):
        raw = a.fixture_bytes()
        self.assertEqual(raw, a.fixture_bytes())
        size, = struct.unpack_from("<I",raw,80)
        self.assertEqual(len(raw),84+50*size)
        edges = collections.Counter()
        orientation = collections.Counter()
        for i in range(size):
            coords = struct.unpack_from("<12fH", raw,84+i*50)
            p,q,r = [tuple(coords[j:j+3]) for j in (3,6,9)]
            self.assertEqual(len({p,q,r}),3)
            for x,y in ((p,q),(q,r),(r,p)):
                edge=tuple(sorted((x,y)))
                edges[edge]+=1
                orientation[edge]+=1 if x<y else -1
        self.assertTrue(all(count==2 for count in edges.values()))
        self.assertTrue(all(count==0 for count in orientation.values()))
        self.assertGreater(size,500)

    def test_fixture_has_all_feature_groups(self):
        faces=a.fixture_faces()
        self.assertTrue(any(0<p[0]<16 for f in faces for p in f))
        self.assertTrue(any(20<p[0]<33 for f in faces for p in f))
        self.assertTrue(any(p[0]>36 for f in faces for p in f))


class GCodeTests(unittest.TestCase):
    def parse(self, dialog, **kwargs):
        return a.parse_gcode(dialog.strip().splitlines(), **kwargs)[0]

    def test_absolute_reset_debt_and_relative_travel(self):
        segments=self.parse("""
        G90
        M82
        G92 E0
        G1 X90 Y90 E2
        ; LAYER_CHANGE
        G1 Z0.2
        G1 X0 Y0
        ;TYPE:Inner wall
        G1X10Y0E3
        G1 E2
        G92 E0
        G1 X20 Y0 E1.5
        M83
        G91
        G1 X10 E1
        G1 Z0.4
        G1 Z-0.4
        G1 X10 E1
        """)
        self.assertEqual([s.extrusion for s in segments],[1,.5,1,1])
        self.assertAlmostEqual(segments[1].start[0],10+10*2/3)
        self.assertEqual([s.z for s in segments],[.2]*4)
        self.assertEqual([s.feature for s in segments],["wall"]*4)

    def test_nonextruding_arc_updates_endpoint(self):
        segments=self.parse("""
        M83
        ;LAYER:0
        G1 Z.2
        G2 X5 Y0 I2.5 J0
        G3 Z.6 I1 J0 P1
        G1 Z.2
        ;TYPE:Inner wall
        G1 X10 E1
        """)
        self.assertEqual(len(segments),1)
        self.assertEqual(segments[0].start,(5.,0.))
        self.assertEqual(segments[0].z,.2)

    def test_per_tool_e_and_coordinate_offsets(self):
        seg=self.parse("""
        ;LAYER:0
        G1 Z.2
        G92 X0 Y0 E0
        ;TYPE:WALL-OUTER
        T0
        G1 X10 E1
        T1
        G92 E0
        G1 X20 E2
        T0
        G1 X30 E2
        G92 X0
        G1 X10 E3
        """,tool_e="per-tool")
        self.assertEqual([s.tool for s in seg],[0,1,0,0])
        self.assertEqual([s.extrusion for s in seg],[1,2,1,1])
        self.assertEqual(seg[-1].end,(40,0))

    def test_overlap_reversed_parallel_not_crossing_perpendicular(self):
        wall=a.Segment((0,0),(10,0),.2,0,"wall",1)
        reversed_solid=a.Segment((8,.02),(1,.02),.2,0,"solid",1)
        crossing=a.Segment((5,-1),(5,1),.2,0,"solid",1)
        adjacent=a.Segment((0,.4),(10,.4),.2,0,"solid",1)
        self.assertAlmostEqual(a.coincident_length(wall,reversed_solid),7)
        self.assertEqual(a.coincident_length(wall,crossing),0)
        self.assertEqual(a.coincident_length(wall,adjacent),0)
        report=a.overlap_report([wall,reversed_solid,crossing,adjacent])
        self.assertEqual(report,{"near_coincident_wall_solid_pairs":1,"pair_overlap_length_mm":7})

    def test_feature_labels_and_unknown_handling(self):
        for label, expected in [("WALL-OUTER","wall"),("WALL_OUTER","wall"),
                                ("External perimeter","wall"),("Internal solid infill","solid"),
                                ("FILL","infill"),("SKIN","solid"),("Prime tower","non_model")]:
            self.assertEqual(a.classify_feature(label),expected)

    def test_unsupported_mode_fails_closed(self):
        for command in ("G20","M200 D1.75","G2 X1 Y1 E1"):
            with self.subTest(command=command):
                with self.assertRaises(ValueError):
                    self.parse(command)
        with self.assertRaisesRegex(ValueError,"No positive"):
            self.parse("G1 X10 E1")
        with self.assertRaisesRegex(ValueError,"No positive"):
            self.parse("M83\n;LAYER:0\nG1 E-2\nG1 X10 E0.5")

    def test_region_and_tool_stats(self):
        seg=[
            a.Segment((0,0),(1,0),.2,0,"wall",1),
            a.Segment((1,1),(2,1),.2,1,"solid",2),
            a.Segment((2,2),(3,3),.2,1,"solid",4),
        ]
        report=a.summarize(seg,region=(0,0,2,2))
        self.assertEqual(report["deposited_filament_mm"],3)
        self.assertEqual(report["layers"][0]["tool_filament_mm"],{"0":1,"1":2})
        self.assertAlmostEqual(report["deposited_volume_mm3"],7.21585,places=4)

    def test_compare_matched_profile_and_layers(self):
        with tempfile.TemporaryDirectory() as directory:
            p=Path(directory)/"in.gcode"
            p.write_text("M83\n;LAYER:0\nG1 Z0.2\n;TYPE:Inner wall\nG1 X4 E1\n"
                         ";TYPE:Internal solid infill\nG1 X0 E2\n; filament used [mm] = 3\n")
            old=a.audit(p,engine="orcaslicer",version="2.5.4",mode="arachne",profile="K1")
            p.write_text("M83\n;LAYER:0\nG1 Z0.2\n;TYPE:Inner wall\nG1 X4 E1\n")
            new=a.audit(p,engine="orcaslicer",version="2.5.5",mode="arachne",profile="K1")
            result=a.compare(old,new)
            self.assertEqual(result["layers"][0]["solid_filament_delta_mm"],-2)
            self.assertEqual(result["layers"][0]["old_pair_overlap_length_mm"],4)
            self.assertEqual(result["layers"][0]["new_pair_overlap_length_mm"],0)
            self.assertTrue(result["diagnostic_only"])
            self.assertEqual(old["reported_material_metadata"],["; filament used [mm] = 3"])
            with self.assertRaisesRegex(ValueError,"matching profile"):
                a.compare(old,{**new,"profile":"other"})
            with self.assertRaisesRegex(ValueError,"Layer heights differ"):
                a.compare(old,{**new,"layers":[]})
            with self.assertRaisesRegex(ValueError,"matching fixture_sha256"):
                a.compare(old,{**new,"fixture_sha256":"a"*64})
            with self.assertRaisesRegex(ValueError,"Invalid fixture SHA"):
                a.audit(p,engine="orcaslicer",version="test",profile="fixture",mode="arachne",fixture_sha256="invalid")

    def test_bambu_total_filament_header_and_planes(self):
        with tempfile.TemporaryDirectory() as directory:
            p=Path(directory)/"in.gcode"
            p.write_text("; total filament length [mm] : 2.0\nM83\n; CHANGE_LAYER\n"
                         "G1 Z.2\n; FEATURE: Inner wall\nG1 X4 E1\n"
                         "G1 Z.3\n; FEATURE: Custom\nG1 X0 E1\n")
            report=a.audit(p,engine="bambustudio",version="test",mode="arachne",profile="fixture")
            self.assertEqual(report["reported_filament_mm"],2)
            self.assertEqual(report["deposition_plane_count"],2)
            self.assertEqual(report["model_labelled_plane_count"],1)
            self.assertEqual(report["deposited_to_reported_ratio"],1)

    def test_local_spike_and_travel_hop(self):
        seg=[a.Segment((0,0),(10,0),z,0,"wall",e) for z,e in [(.2,1),(.4,2),(.6,1)]]
        report=a.summarize(seg)
        self.assertEqual(report["layers"][1]["local_extrusion_spike_ratio"],2)
        self.assertNotIn("local_extrusion_spike_ratio",report["layers"][0])


if __name__=="__main__":
    unittest.main()
