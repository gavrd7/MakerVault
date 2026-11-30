"""Snapmaker Orca native painted component integration regressions.

The official unmodified U1 binary acceptance is mandatory in its own workflow.
These structural and spatial tests verify this project never weakens the
shared validator or mistakes prime tower E for source model colour deposition.
"""
import io
import json
import unittest
import zipfile

from core.slicer_snapmaker_painted_project import add_snapmaker_painted_components
from core.slicer_snapmaker_paint_audit import audit_snapmaker_painted_model
from core.slicer_material_gcode_audit import MaterialGcodeAuditError
from slicer_worker.snapmaker_component_validation import validate_snapmaker_painted_components
from slicer_worker.runner import WorkerError
from scripts.build_snapmaker_paint_fixture import build as native_paint_fixture
from scripts.build_slicer_multimodel_fixture import cube_fixture_stl


class SnapmakerNativeComponentPaintTests(unittest.TestCase):
    def setUp(self):
        self.machine = json.dumps({
            "name": "Snapmaker U1 (0.4 nozzle)",
            "nozzle_diameter": ["0.4"] * 4,
            "single_extruder_multi_material": "0",
        }).encode()
        self.process = b'{"name":"0.20mm Standard @Snapmaker U1 (0.4 nozzle)"}'
        self.material = json.dumps({
            "name": "Snapmaker PLA Basic @U1",
            "filament_type": ["PLA"],
            "filament_diameter": ["1.75"],
        }).encode()
        self.palette = (self.material,) * 4
        self.colours = ("#666666", "#FFCC00", "#00AACC", "#EE44AA")

    def project(self, count=2):
        source = native_paint_fixture(count)
        return add_snapmaker_painted_components(
            source, printer=self.machine, process=self.process,
            filaments=self.palette[:count], colours=self.colours[:count])

    def test_two_and_four_model_regions_survive_strict_worker_reconstruction(self):
        for count in (2, 4):
            with self.subTest(count=count):
                result = self.project(count)
                self.assertTrue(validate_snapmaker_painted_components(
                    result,printer=self.machine,process=self.process,
                    filaments=self.palette[:count]))
                with zipfile.ZipFile(io.BytesIO(result)) as archive:
                    self.assertIn("Metadata/project_settings.config", archive.namelist())
                    self.assertIn(b"components", archive.read("3D/3dmodel.model"))
                    self.assertIn(b"paint_color", archive.read("3D/3dmodel.model"))
                    self.assertNotIn(b"Snapmaker_Orca-2.4.1",
                                     archive.read("3D/3dmodel.model"))

    def test_two_painted_modifier_models_retain_independent_native_tool_and_region_parts(self):
        from core.slicer_modifier_3mf import export_modifier_3mf_fixture
        from scripts.build_snapmaker_paint_fixture import build_painted_region
        _, sources = build_painted_region("pair",return_sources=True)
        for index,(item,_mesh) in enumerate(sources):
            item["modifier_volumes"] = [{
                "id": f"40452d61-45ac-42c8-b5ce-93422f903ac{index}",
                "kind":"negative", "shape":"box", "coordinate_space":"world",
                "x_mm":item["x_mm"],"y_mm":item["y_mm"],"z_mm":10,
                "width_mm":6,"depth_mm":6,"height_mm":8,
                "rotation_xyz_deg":[0,0,0],"scale_xyz_percent":[100,100,100],
                "settings":{},
            }]
        regional = export_modifier_3mf_fixture(
            sources,bed_width=220,bed_depth=220,
            native_tool_indices=[0,0],native_colour_tools=[{1:1},{1:1}])
        packaged = add_snapmaker_painted_components(
            regional,printer=self.machine,process=self.process,
            filaments=self.palette[:2],colours=self.colours[:2])
        self.assertEqual(validate_snapmaker_painted_components(
            packaged,printer=self.machine,process=self.process,
            filaments=self.palette[:2]),"painted_multi_region")
        with zipfile.ZipFile(io.BytesIO(packaged)) as archive:
            model = archive.read("3D/3dmodel.model")
            self.assertGreaterEqual(model.count(b"<components>"),2)
            self.assertIn(b"paint_color",model)

    def test_typed_regions_keep_audits_for_both_the_palette_and_cutter(self):
        from scripts.build_snapmaker_paint_fixture import build_painted_region

        for kind in ("modifier", "negative"):
            with self.subTest(kind=kind):
                project = build_painted_region(kind)
                def validate(data):
                    return validate_snapmaker_painted_components(
                        data, printer=self.machine, process=self.process, filaments=self.palette[:2])
                self.assertEqual(validate(project), "painted_region")
                output = io.BytesIO()
                with zipfile.ZipFile(io.BytesIO(project)) as source, zipfile.ZipFile(output, "w") as target:
                    for name in source.namelist():
                        data = source.read(name)
                        if name == "3D/3dmodel.model":
                            self.assertIn(b'paint_color="8"', data)
                            data = data.replace(b'paint_color="8"', b'paint_color="0C"')
                        target.writestr(name, data)
                with self.assertRaises(WorkerError):
                    validate(output.getvalue())

    def test_original_preset_mismatch_fails_closed(self):
        result = self.project(2)
        with self.assertRaisesRegex(WorkerError, "identity"):
            validate_snapmaker_painted_components(
                result,printer=self.machine,
                process=b'{"name":"Unselected process"}',
                filaments=self.palette[:2])
        with self.assertRaisesRegex(WorkerError, "filament vectors"):
            validate_snapmaker_painted_components(
                result,printer=self.machine,process=self.process,
                filaments=(self.material,json.dumps({
                    "name":"Other filament", "filament_type":["PLA"],
                    "filament_diameter":["1.75"]}).encode()))

    def test_overlap_of_bounding_boxes_is_not_a_plate_wide_slice_ban(self):
        from core.slicer_snapmaker_paint_audit import audit_snapmaker_painted_plate
        mesh = cube_fixture_stl()
        base = {"x_mm":0,"y_mm":0,"z_mm":0,"rotation_deg":45,
                "rotation_xyz_deg":[0,0],"scale_percent":100,
                "scale_xyz_percent":[100,100,100]}
        first = (base, mesh)
        second = ({**base,"x_mm":20,"y_mm":20}, mesh)
        # Rotated diamond footprints are physically disjoint along X+Y,
        # despite intersecting axis-aligned XY bounding boxes. Both models
        # remain on the bed; no unqualified elevated placement is needed.
        from core.slicer_prusa_spatial_layers import _bounds
        b1 = _bounds(first,220,220)
        b2 = _bounds(second,220,220)
        self.assertLess(b2[0],b1[1])
        self.assertLess(b2[2],b1[3])
        # At 45 degrees these two cubes are diamonds in XY. Their centres
        # are 20 mm apart on each axis, beyond the separating X+Y plane.
        self.assertGreater(20+20, (b1[1]-b1[0]+b1[3]-b1[2])/2)
        lines = ["G90","M82","T0","G92 E0",f"G0 X{(b1[0]+b1[1])/2:.3f} Y{(b1[2]+b1[3])/2:.3f} Z{b1[4]+1:.3f}"]
        for n in range(1,35):
            lines.append(f"G1 X{(b1[0]+b1[1])/2+n*.1:.3f} Y{(b1[2]+b1[3])/2:.3f} E{n*.11:.3f}")
        lines += ["T1","G92 E0",f"G0 X{(b2[0]+b2[1])/2:.3f} Y{(b2[2]+b2[3])/2:.3f} Z{b2[4]+1:.3f}"]
        for n in range(1,35):
            lines.append(f"G1 X{(b2[0]+b2[1])/2+n*.1:.3f} Y{(b2[2]+b2[3])/2:.3f} E{n*.11:.3f}")
        report = audit_snapmaker_painted_plate(("\n".join(lines)+"\n").encode(),
            [first,second], [{0},{1}],bed_width=220,bed_depth=220)
        self.assertGreaterEqual(report[0]["model_positive_e_moves_by_tool"][0],20)
        self.assertGreaterEqual(report[1]["model_positive_e_moves_by_tool"][1],20)
        with self.assertRaisesRegex(MaterialGcodeAuditError,"model-region"):
            audit_snapmaker_painted_plate(("\n".join(lines)+"\n").encode(),
                [first,second], [{1},{0}],bed_width=220,bed_depth=220)

    def test_native_paint_must_extrude_inside_source_not_only_prime_tower(self):
        model = ({
            "x_mm":0,"y_mm":0,"z_mm":0,"rotation_deg":0,
            "rotation_xyz_deg":[0,0],"scale_percent":100,
            "scale_xyz_percent":[100,100,100]},cube_fixture_stl())
        code = ["G90","M82","T0","G92 E0","G0 X110 Y110 Z2"]
        code += [f"G1 X{110+n*.1:.2f} Y110 E{n*.15:.3f}" for n in range(1,31)]
        code += ["T1","G92 E0","G0 X111 Y111 Z2"]
        code += [f"G1 X{111+n*.1:.2f} Y111 E{n*.15:.3f}" for n in range(1,31)]
        result=audit_snapmaker_painted_model(
            ("\n".join(code)+"\n").encode(),model,
            bed_width=220,bed_depth=220,expected_tools={0,1})
        self.assertGreater(result["model_positive_e_moves_by_tool"][1],20)
        from core.slicer_snapmaker_paint_audit import audit_snapmaker_painted_plate
        for second, reason in ((model, "model-region"), (({**model[0], "x_mm": 35}, model[1]), "model-region")):
            with self.subTest(reason=reason), self.assertRaisesRegex(MaterialGcodeAuditError, reason):
                audit_snapmaker_painted_plate(
                    "\n".join(code).encode(), [model, second], [{0, 1}, {0, 1}],
                    bed_width=220, bed_depth=220)
        tower=["G90","M82","T0","G92 E0","G0 X110 Y110 Z2"]
        tower += [f"G1 X{110+n*.1:.2f} Y110 E{n*.15:.3f}" for n in range(1,31)]
        tower += ["T1","G92 E0","G0 X40 Y40 Z2"]
        tower += [f"G1 X{40+n*.1:.2f} Y40 E{n*.15:.3f}" for n in range(1,31)]
        with self.assertRaisesRegex(MaterialGcodeAuditError,"model-region"):
            audit_snapmaker_painted_model(
                ("\n".join(tower)+"\n").encode(),model,
                bed_width=220,bed_depth=220,expected_tools={0,1})
