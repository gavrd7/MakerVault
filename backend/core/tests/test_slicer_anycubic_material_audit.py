"""Anycubic native logical material G-code must deposit on the source models.

No printer connection, ACE bay map or firmware command is part of this audit.
"""
from django.test import SimpleTestCase

from core.slicer_approval import fixture_stl
from core.slicer_material_gcode_audit import MaterialGcodeAuditError
from core.slicer_anycubic_material_audit import audit_anycubic_native_plate
from core.slicer_prusa_spatial_layers import _bounds


class AnycubicSourceLocalMaterialAuditTests(SimpleTestCase):
    def setUp(self):
        mesh=fixture_stl()
        self.sources=[
            ({"instance_id":"a","x_mm":-35,"y_mm":0,
              "rotation_deg":0,"scale_percent":100},mesh),
            ({"instance_id":"b","x_mm":35,"y_mm":0,
              "rotation_deg":0,"scale_percent":100},mesh),
        ]
        self.kwargs={"version":"2.0.0.7","bed_width":220,"bed_depth":220,
                     "printer_id":"printer",
                     "tool_bindings":{"virtual-a":0,"virtual-b":1}}
        self.centres=[]
        for source in self.sources:
            xmin,xmax,ymin,ymax,zmin,zmax=_bounds(source,220,220)
            self.centres.append(((xmin+xmax)/2,(ymin+ymax)/2,(zmin+zmax)/2))

    def gcode(self, *, misrouted=False, purge_only=False):
        rows=["G90","M83"]
        for tool,(x,y,z) in enumerate(self.centres):
            rows.append("T%d" % (1 if misrouted and tool==0 else tool))
            if purge_only and tool==1:
                x,y=190,200
            rows.append("G0 X%.4f Y%.4f Z%.4f" % (x-.1,y,z))
            for index in range(30):
                xdelta=.1 if index%2==0 else -.1
                rows.append("G1 X%.4f Y%.4f E0.18" % (x+xdelta,y))
        return ("\n".join(rows)+"\n").encode()

    def test_two_models_have_exclusive_source_local_positive_extrusion(self):
        proof=audit_anycubic_native_plate(
            self.gcode(),self.sources,(0,1),**self.kwargs)
        self.assertEqual([list(row["model_positive_e_moves_by_tool"].values())
                          for row in proof],[[30],[30]])

    def test_foreign_tool_and_purge_only_are_not_counted_as_model_material(self):
        for data in (self.gcode(misrouted=True),self.gcode(purge_only=True)):
            with self.subTest(data=data[:50]), self.assertRaises(MaterialGcodeAuditError):
                audit_anycubic_native_plate(data,self.sources,(0,1),**self.kwargs)

    def test_three_and_four_materials_require_model_local_deposition(self):
        """The G-code audit uses logical tool IDs, not physical ACE bay IDs."""
        for count in (3, 4, 8, 16):
            with self.subTest(count=count):
                models = []
                positions = []
                for index in range(count):
                    offset = (-60, -20, 20, 60)[index % 4]
                    row = (-60, -20, 20, 60)[index // 4]
                    item = {"instance_id": str(index), "x_mm": offset,
                            "y_mm": row, "rotation_deg": 0,
                            "scale_percent": 100}
                    models.append((item, fixture_stl()))
                    xmin, xmax, ymin, ymax, zmin, zmax = _bounds((item, fixture_stl()), 220, 220)
                    positions.append(((xmin+xmax)/2, (ymin+ymax)/2, (zmin+zmax)/2))
                lines = ["G90", "M83"]
                for index, (x, y, z) in enumerate(positions):
                    lines.append("T%d" % index)
                    lines.append("G0 X%.4f Y%.4f Z%.4f" % (x-.1, y, z))
                    for step in range(30):
                        lines.append("G1 X%.4f Y%.4f E0.18" %
                                     (x + (.1 if step%2 == 0 else -.1), y))
                raw = ("\n".join(lines) + "\n").encode()
                kwargs = {
                    **self.kwargs, "tool_bindings": {
                        "virtual-%d" % tool: tool for tool in range(count)},
                    "reviewed_expansion": count > 4,
                    "reviewed_full_expansion": count > 8,
                }
                result = audit_anycubic_native_plate(
                    raw, models, tuple(range(count)), **kwargs)
                self.assertEqual(len(result), count)
                for source in result:
                    self.assertEqual(sum(source["model_positive_e_moves_by_tool"].values()),
                                     30)
                # Replacing one tool with its neighbour cannot be accepted,
                # even though all other tools still deposit positive E.
                corrupted = raw.replace(("T%d\n" % (count-1)).encode(),
                                        ("T%d\n" % (count-2)).encode(), 1)
                with self.assertRaises(MaterialGcodeAuditError):
                    audit_anycubic_native_plate(
                        corrupted, models, tuple(range(count)), **kwargs)

    def test_unqualified_version_or_virtual_tool_is_rejected(self):
        with self.assertRaisesRegex(MaterialGcodeAuditError,"qualified"):
            audit_anycubic_native_plate(self.gcode(),self.sources,(0,1),
                **{**self.kwargs,"version":"2.0.0.8"})
        with self.assertRaisesRegex(MaterialGcodeAuditError,"mappings"):
            audit_anycubic_native_plate(self.gcode(),self.sources,(0,4),**self.kwargs)

    def test_independent_support_paths_cannot_pass_as_wall_colour_or_leak(self):
        from core.slicer_snapmaker_paint_audit import audit_snapmaker_painted_plate
        # Use the actual geometry bounds, then simulate separately tagged
        # moving extrusion in the two source footprints.
        columns = [[_bounds(self.sources[0], 220, 220)], []]
        x, y, z = self.centres[0]
        columns[0] = [(x-1, x+1, y-1, y+1, z+1, z+1)]
        rows = ["G90", "M83"]
        def deposit(tool, index, role):
            x, y, z = self.centres[index]
            rows.extend([f"T{tool}", f";TYPE:{role}", f"G0 X{x-.1} Y{y} Z{z}"])
            rows.extend(f"G1 X{x+(.1 if i%2==0 else -.1)} Y{y} E0.18" for i in range(30))
        for tool, index in ((0,0),(1,0),(2,1),(3,1)):
            deposit(tool,index,"Outer wall")
        wall_rows = list(rows)
        def audit():
            return audit_snapmaker_painted_plate(
                ("\n".join(rows)+"\n").encode(), self.sources, [{0,1},{2,3}],
                bed_width=220, bed_depth=220, require_exclusive_tools=True,
                support_columns=columns)
        with self.assertRaises(MaterialGcodeAuditError):
            audit()
        deposit(3,0,"Support interface")
        self.assertEqual(len(audit()),2)
        deposit(2,1,"Support")
        with self.assertRaises(MaterialGcodeAuditError):
            audit()
        rows[:] = wall_rows
        deposit(3,0,"Support")
        deposit(3,0,"Outer wall")
        with self.assertRaises(MaterialGcodeAuditError):
            audit()
