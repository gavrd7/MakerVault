"""Official U1 one-model native support/fuzzy process and spatial safety tests."""
import io
import json
import unittest
import zipfile
from unittest.mock import patch
from types import SimpleNamespace
from defusedxml import ElementTree as SafeET

from django.test import SimpleTestCase
from core.slicer_snapmaker_adapter import prepare_job_profiles, SnapmakerMappingError
from core.slicer_execution import _validate_plate_execution, SlicerExecutionError
from core.slicer_snapmaker_semantic_audit import audit_snapmaker_semantic_output
from core.slicer_material_gcode_audit import MaterialGcodeAuditError
from scripts.build_snapmaker_semantic_fixture import make, overhang_fixture_stl
from scripts.build_slicer_multimodel_fixture import cube_fixture_stl
from slicer_worker.three_mf_validation import validate_worker_3mf


class SnapmakerNativeSemanticMappingTests(SimpleTestCase):
    @staticmethod
    def item(kind):
        return {
            "instance_id": "semantic", "asset_id": "source",
            "x_mm":0, "y_mm":0, "z_mm":0,
            "rotation_deg":0,"rotation_xyz_deg":[0,0],
            "scale_percent":100,"scale_xyz_percent":[100,100,100],
            kind:{"version":2,"signature":"12:aabbccdd",
                  "regions":[{"slot":0,"patches":[{"face":0,"polygon":[
                      [0.,0.,0.],[1.,0.,0.],[0.,1.,0.]]}]}]},
        }

    @patch("core.slicer_execution.trusted_plate_dimensions", return_value=(220, 220))
    def test_independent_masks_and_rotated_open_cut_reach_queue(self, _dimensions):
        from scripts.build_snapmaker_paint_fixture import build_painted_region
        _, bracket = make("support-fuzzy", preserve_native_placement=True, return_source=True)
        _, cube = make("seam", full_facet=True, preserve_native_placement=True, return_source=True)
        job = SimpleNamespace(engine="snapmakerorca", engine_version="2.4.1", printer_profile_id="u1",
                              printer_profile=SimpleNamespace(), printer_id="u1", filament_profile_id="pla",
                              settings={"plate_objects": [bracket[0], {**cube[0], "x_mm": 45}]})
        self.assertTrue(_validate_plate_execution(job))
        _, sources = build_painted_region("negative", semantic="seam", return_sources=True)
        obj = sources[0][0]
        obj.pop("colour_paint")
        obj.pop("material_slot")
        obj["modifier_volumes"][0].update(x_mm=obj["x_mm"]+9, rotation_xyz_deg=[12, 18, 32])
        job.settings["plate_objects"] = [obj]
        self.assertTrue(_validate_plate_execution(job))

    @patch("core.slicer_execution.trusted_plate_dimensions", return_value=(220,220))
    def test_server_keeps_one_support_or_fuzzy_mode_only(self, _bounds):
        for kind in ("support_paint", "fuzzy_skin_paint"):
            with self.subTest(kind=kind):
                item=self.item(kind)
                job=SimpleNamespace(
                    engine="snapmakerorca",engine_version="2.4.1",
                    printer_profile_id="u1",printer_profile=SimpleNamespace(),
                    printer_id="u1",filament_profile_id="pla",
                    settings={"plate_objects":[item]})
                self.assertTrue(_validate_plate_execution(job))
                item["modifier_volumes"]=[{"kind":"negative"}]
                with self.assertRaises(SlicerExecutionError):
                    _validate_plate_execution(job)
                item.pop("modifier_volumes")
                job.settings["multi_material_test"]=True
                with self.assertRaises(SlicerExecutionError):
                    _validate_plate_execution(job)
                job.settings.pop("multi_material_test")
                item["seam_paint"]={"version":2, "regions":[{"slot":0}]}
                with self.assertRaises(SlicerExecutionError):
                    _validate_plate_execution(job)

    @patch("core.slicer_snapmaker_adapter.apply_orca_job_overrides")
    @patch("core.slicer_snapmaker_adapter.apply_process_overrides")
    def test_existing_native_process_maps_only_selected_semantic(self, settings, orca):
        orca.return_value=(b'{"name":"Standard"}',b'{"name":"PLA"}')
        settings.side_effect=lambda payload, changes:payload
        for kind in ("support_paint","fuzzy_skin_paint"):
            with self.subTest(kind=kind):
                plate=[self.item(kind)]
                output,_filament=prepare_job_profiles(
                    engine="snapmakerorca",version="2.4.1",
                    process=b'{"name":"Standard"}',filament=b'{"name":"PLA"}',
                    plate="default",plate_objects=plate,process_overrides={},
                    native_semantic=kind)
                result=json.loads(output)
                if kind=="support_paint":
                    self.assertEqual(result["enable_support"],"1")
                    self.assertEqual(result["support_type"],"normal(manual)")
                    plate[0][kind]["regions"][0]["slot"] = 1
                    blocked, _ = prepare_job_profiles(
                        engine="snapmakerorca", version="2.4.1", process=b"{}",
                        filament=b"{}", plate="default", plate_objects=plate,
                        process_overrides={}, native_semantic=kind)
                    self.assertEqual(json.loads(blocked)["support_type"], "normal(auto)")
                else:
                    self.assertEqual(result["fuzzy_skin"],"none")
                    self.assertEqual(result["fuzzy_skin_point_distance"],"0.5")
                    self.assertEqual(result["fuzzy_skin_thickness"],"0.25")
                with self.assertRaises(SnapmakerMappingError):
                    prepare_job_profiles(
                        engine="snapmakerorca",version="2.4.1",
                        process=b'{}',filament=b'{}',plate="default",
                        plate_objects=plate,process_overrides={})

    @patch("core.slicer_execution.plan_native_multimaterial",
           return_value=("independent_toolheads", {"head-0": 0, "head-1": 1}, ()))
    @patch("core.slicer_execution.resolved_native_profile",
           return_value=b'{"nozzle_diameter":["0.4","0.4"],"single_extruder_multi_material":"0"}')
    @patch("core.slicer_execution.trusted_plate_dimensions", return_value=(220, 220))
    def test_painted_job_admits_each_native_semantic_combination(self, dimensions, native, routing):
        from scripts.build_snapmaker_paint_fixture import build, PRINTER_ID

        for kind in ("support", "seam", "fuzzy", "support-fuzzy"):
            with self.subTest(kind=kind):
                _, (item, _) = build(2, semantic=kind, return_source=True)
                item["asset_id"] = "painted-source"
                job = SimpleNamespace(
                    engine="snapmakerorca", engine_version="2.4.1", owner=None,
                    printer_profile=SimpleNamespace(), printer_profile_id="machine",
                    printer_id=PRINTER_ID, filament_profile_id="pla",
                    settings={"multi_material_test": True, "plate_objects": [item]})
                self.assertTrue(_validate_plate_execution(job))

    def test_3mf_production_identity_preserves_model_without_process_overrides(self):
        for kind in ("support","fuzzy"):
            with self.subTest(kind=kind):
                raw=make(kind,preserve_native_placement=True)
                validate_worker_3mf(raw)
                with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                    model=SafeET.fromstring(archive.read("3D/3dmodel.model"))
                    conf=SafeET.fromstring(archive.read("Metadata/model_settings.config"))
                self.assertEqual(len(conf.findall("object")),1)
                self.assertFalse(conf.findall("object")[0].findall("metadata"))
                self.assertEqual(len(model.findall(".//{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}item")),1)

    def test_native_output_audit_needs_real_positive_model_region_e(self):
        item=self.item("fuzzy_skin_paint")
        source=(item,cube_fixture_stl())
        prefix=["G90","M82","G92 E0",";FEATURE: Outer wall","G0 X100 Y100 Z10"]
        fuzzy=prefix+[f"G1 X{100+i*.2:.2f} Y100 Z10 E{i*.1:.3f}" for i in range(1,51)]
        report=audit_snapmaker_semantic_output(
            ("\n".join(fuzzy)+"\n").encode(),source,bed_width=220,bed_depth=220,
            kind="fuzzy_skin_paint")
        self.assertGreater(report["positive_e_semantic_moves"],40)
        with self.assertRaises(MaterialGcodeAuditError):
            audit_snapmaker_semantic_output(
                ("\n".join(prefix)+"\n").encode(),source,
                bed_width=220,bed_depth=220,kind="fuzzy_skin_paint")
        support=(self.item("support_paint"),overhang_fixture_stl()[0])
        lines=["G90","M82","G92 E0",";FEATURE: Support","G0 X120 Y110 Z10"]
        lines+=[f"G1 X{120+i*.2:.2f} Y110 Z10 E{i*.1:.3f}" for i in range(1,51)]
        report=audit_snapmaker_semantic_output(
            ("\n".join(lines)+"\n").encode(),support,
            bed_width=220,bed_depth=220,kind="support_paint")
        self.assertGreater(report["positive_e_semantic_moves"],40)
