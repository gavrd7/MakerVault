"""Snapmaker fork integration tests: keep native identity distinct from Orca."""
import json
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from core.slicer_snapmaker_adapter import (
    SnapmakerMappingError, mapping_contract, prepare_job_profiles, native_tool_topology,
    prepare_native_cli_compatibility, prepare_native_multitool_palette,
)
from core.slicer_native_resolution import resolved_native_profile
from core.slicer_execution import _check_profile_integrity
from core.slicer_capabilities import native_capabilities


class SnapmakerMappingTests(SimpleTestCase):
    def test_contract_keeps_unverified_native_features_closed(self):
        contract = mapping_contract("snapmakerorca", "2.4.1")
        self.assertEqual(contract["profile_family"], "orca-json")
        self.assertTrue(contract["native_execution_verified"])
        self.assertFalse(contract["printer_submission_verified"])
        self.assertIn("four_tool_deposition", contract["verified_offline_fixtures"])
        self.assertIn("single_model_variable_layers", contract["verified_offline_fixtures"])
        self.assertIn("single_model_axis_aligned_negative_box", contract["verified_offline_fixtures"])
        self.assertNotIn("negative_volumes", contract["pending_binary_fixtures"])
        self.assertIn("physical_tool_change", contract["pending_binary_fixtures"])
        self.assertIn("process_controls", contract["shared_routes"])

    def test_editor_reports_only_actually_qualified_native_surface_features(self):
        caps = native_capabilities("snapmakerorca", "2.4.1")
        self.assertEqual(caps["variable_layer_profile"]["status"], "verified")
        self.assertEqual(caps["colour_paint"]["status"], "test_only")
        for key in ("support_paint", "fuzzy_skin_paint"):
            self.assertEqual(caps[key]["status"], "test_only")
        self.assertEqual(caps["seam_paint"]["status"], "test_only")
        # The same state contract feeds desktop and mobile via the Slicer API.

    def test_new_stable_offline_proof_does_not_inherit_other_features(self):
        contract = mapping_contract("snapmakerorca", "2.4.3")
        self.assertTrue(contract["native_execution_verified"])
        self.assertIn("four_tool_deposition", contract["verified_offline_fixtures"])
        self.assertNotIn("single_model_variable_layers", contract["verified_offline_fixtures"])
        self.assertIn("single_model_variable_layers", contract["pending_binary_fixtures"])
        self.assertFalse(contract["printer_submission_verified"])
        self.assertEqual(native_capabilities("snapmakerorca", "2.4.3")["variable_layer_profile"]["status"], "test_only")

    def test_independent_layer_schedules_only_disable_incompatible_tower(self):
        from core.slicer_snapmaker_adapter import independent_layer_schedules
        a = {"variable_layer_profile": {"version": 1, "bands": [{"from_mm": 2, "to_mm": 8, "layer_mm": .12}]}}
        self.assertFalse(independent_layer_schedules([a]))
        self.assertFalse(independent_layer_schedules([a, a]))
        self.assertFalse(independent_layer_schedules([{}, {}]))
        self.assertTrue(independent_layer_schedules([a, {}]))

    def test_no_fallback_to_stock_orca_version(self):
        for engine, version in (
            ("orcaslicer", "2.4.1"), ("snapmakerorca", "2.5.0"),
            ("snapmakerorca", ""), ("snapmakerorca", "v2.4.1"),
        ):
            with self.subTest(engine=engine, version=version):
                with self.assertRaises(SnapmakerMappingError):
                    mapping_contract(engine, version)

    @patch("core.slicer_snapmaker_adapter.apply_process_overrides")
    @patch("core.slicer_snapmaker_adapter.apply_orca_job_overrides")
    def test_uses_existing_shared_controls_on_ephemeral_copies(self, orca, process):
        original = b'{"name":"Original"}'
        filament = b'{"name":"Snapmaker PLA"}'
        orca.return_value = (b'{"curr_bed_type":null}', filament)
        process.return_value = b'{"wall_loops":"3"}'
        result = prepare_job_profiles(
            engine="snapmakerorca", version="2.4.1",
            process=original, filament=filament, plate="default",
            plate_objects=[{"color": "#AABBCC"}],
            process_overrides={"wall_loops": 3},
        )
        self.assertEqual(result, (b'{"wall_loops":"3"}', filament))
        orca.assert_called_once()
        process.assert_called_once_with(
            b'{"curr_bed_type":null}', {"wall_loops": 3})
        self.assertEqual(original, b'{"name":"Original"}')

    @patch("core.slicer_snapmaker_adapter.apply_orca_job_overrides")
    def test_native_paint_is_not_silently_dropped(self, orca):
        with self.assertRaisesRegex(SnapmakerMappingError, "verified fixture"):
            prepare_job_profiles(
                engine="snapmakerorca", version="2.4.1",
                process=b"{}", filament=b"{}", plate="default",
                plate_objects=[{"colour_paint": {"regions": [{"face": 1}]}}],
                process_overrides={},
            )
        orca.assert_not_called()

    @patch("core.slicer_snapmaker_adapter.apply_process_overrides",
           side_effect=lambda raw, overrides: raw)
    @patch("core.slicer_snapmaker_adapter.apply_orca_job_overrides",
           side_effect=lambda process, filament, *args, **kwargs: (process, filament))
    def test_native_front_seam_maps_to_random_offline_without_changing_stored_preset(
            self, _orca, _process):
        original = b'{"name":"U1 process","seam_position":"aligned"}'
        filament = b'{"name":"U1 PLA"}'
        item = {"seam_paint":{"regions":[{"slot":0,"patches":[{"face":4}]}]}}
        derived, selected = prepare_job_profiles(
            engine="snapmakerorca", version="2.4.1",
            process=original, filament=filament, plate="default",
            plate_objects=[item], process_overrides={},
            native_semantic="seam_paint",
        )
        self.assertEqual(json.loads(derived)["seam_position"], "random")
        self.assertEqual(selected, filament)
        self.assertEqual(json.loads(original)["seam_position"], "aligned")
        with self.assertRaisesRegex(SnapmakerMappingError, "verified fixture"):
            prepare_job_profiles(
                engine="snapmakerorca", version="2.4.1",
                process=original, filament=filament, plate="default",
                plate_objects=[item], process_overrides={},
            )

    @patch("core.slicer_native_resolution.SlicerProfile.objects")
    def test_snapmaker_inheritance_never_uses_orca_or_other_owner(self, objects):
        import hashlib
        from io import BytesIO
        parent_doc = b'{"name":"Snapmaker Base","wall_loops":"3"}'
        child_doc = b'{"name":"Snapmaker Child","inherits":"Snapmaker Base","wall_loops":"4"}'
        def profile(pk, name, raw, engine="snapmakerorca", owner=5):
            storage = SimpleNamespace(open=lambda name, mode: BytesIO(raw))
            file = SimpleNamespace(name=name, storage=storage)
            asset = SimpleNamespace(file=file, owner_id=owner)
            return SimpleNamespace(pk=pk, name=name, engine=engine,
                engine_version="2.4.1", kind="process", owner_id=owner,
                source_scope="Snapmaker/OrcaSlicer@v2.4.1",
                file_asset=asset, content_sha256=hashlib.sha256(raw).hexdigest())
        parent = profile(1, "Snapmaker Base", parent_doc)
        child = profile(2, "Snapmaker Child", child_doc)
        # The ORM query is asserted as part of the safety contract, rather
        # than allowing a same-named stock OrcaSlicer parent.
        queryset = objects.select_related.return_value.filter.return_value
        queryset.__getitem__.return_value = [parent]
        result = json.loads(resolved_native_profile(child))
        self.assertEqual(result["wall_loops"], "4")
        self.assertNotIn("inherits", result)
        self.assertEqual(objects.select_related.return_value.filter.call_args.kwargs,
            {"owner_id": 5, "engine": "snapmakerorca",
             "engine_version": "2.4.1", "kind": "process",
             "name": "Snapmaker Base",
             "source_scope": "Snapmaker/OrcaSlicer@v2.4.1"})

    @patch("core.slicer_native_resolution.resolved_native_profile", return_value=b'{}')
    @patch("core.slicer_profiles.inspect_native_profile")
    def test_snapmaker_imported_chain_is_checked_before_execution(self, inspect, resolve):
        inspect.return_value = {"sha256": "a" * 64}
        profile = SimpleNamespace(owner_id=5, engine="snapmakerorca",
            engine_version="2.4.1", kind="filament", name="Snapmaker PLA",
            content_sha256="a"*64, file_asset=SimpleNamespace())
        job = SimpleNamespace(owner_id=5, engine="snapmakerorca",
            engine_version="2.4.1", filament_preset="Snapmaker PLA")
        _check_profile_integrity(profile, job, "filament")
        resolve.assert_called_once_with(profile)

    def test_native_u1_four_toolheads_derive_from_exact_child_profile(self):
        # Official Snapmaker 2.4.1 U1 0.4 nozzle child overrides the
        # fdm_U1 parent's five-entry machine defaults.
        child = {"printer_model": "Snapmaker U1",
                 "nozzle_diameter": ["0.4"] * 4,
                 "single_extruder_multi_material": "0"}
        result = native_tool_topology(json.dumps(child).encode())
        self.assertEqual(result["native_tool_count"], 4)
        self.assertEqual(result["topology"], "independent_toolheads")
        self.assertFalse(result["physical_tool_mapping_verified"])
        self.assertFalse(result["printer_submission_verified"])

    def test_toolhead_count_is_preset_driven_not_hardcoded_to_four(self):
        for count in (1, 2, 5, 8):
            with self.subTest(count=count):
                result = native_tool_topology(json.dumps({
                    "nozzle_diameter": ["0.4"] * count,
                    "single_extruder_multi_material": "0",
                }))
                self.assertEqual(result["native_tool_count"], count)
        self.assertEqual(native_tool_topology(json.dumps({
            "nozzle_diameter": ["0.4"] * 5,
            "single_extruder_multi_material": "1",
        }))["topology"], "single_nozzle_changer")

    def test_invalid_nozzle_topology_fails_closed(self):
        for nozzles in ([], ["nan"], ["0"], ["0.4", None], [True],
                        ["0.4"] * 65, "0.4"):
            with self.subTest(nozzles=nozzles):
                with self.assertRaises(SnapmakerMappingError):
                    native_tool_topology(json.dumps({"nozzle_diameter": nozzles}))

    def test_official_u1_compatibility_is_exact_not_brand_based(self):
        machine = b'{"name":"Snapmaker U1 (0.4 nozzle)"}'
        process = b'{"compatible_printers":["Snapmaker U1 (0.4 nozzle)"]}'
        for filament, compatible in (
            (b'{"compatible_printers":["Snapmaker U1 (0.4 nozzle)"]}', True),
            (b'{"compatible_printers":["Snapmaker A350 (0.4 nozzle)"]}', False),
        ):
            with self.subTest(compatible=compatible):
                with patch("core.slicer_snapmaker_adapter.apply_orca_job_overrides",
                           return_value=(b"{}", b"{}")), patch(
                           "core.slicer_snapmaker_adapter.apply_process_overrides",
                           return_value=b"{}"):
                    kwargs = {
                        "engine": "snapmakerorca", "version": "2.4.1",
                        "printer": machine, "process": process,
                        "filament": filament, "plate": "default",
                        "plate_objects": [], "process_overrides": {},
                    }
                    if compatible:
                        self.assertEqual(prepare_job_profiles(**kwargs), (b"{}", b"{}"))
                    else:
                        with self.assertRaisesRegex(SnapmakerMappingError, "not compatible"):
                            prepare_job_profiles(**kwargs)

    def test_queue_admission_rejects_incompatible_snapmaker_filament_before_slice(self):
        from core.slicer_execution import validate_scheduling, SlicerExecutionError
        profile = SimpleNamespace(engine="snapmakerorca")
        job = SimpleNamespace(engine="snapmakerorca", engine_version="2.4.1",
                              status="draft", output_asset_id=None, owner_id=1,
                              printer=SimpleNamespace(is_active=True, owner_id=1),
                              input_asset=SimpleNamespace(owner_id=1, category="mesh"),
                              printer_profile=profile)
        machine = b'{"name":"Creality K1 0.4 nozzle"}'
        process = b'{"compatible_printers":["Creality K1 0.4 nozzle"]}'
        incompatible = b'{"compatible_printers":["Snapmaker U1 0.4 nozzle"]}'
        compatible = b'{"compatible_printers":["Creality K1 0.4 nozzle"]}'
        with patch("core.slicer_execution._validate_plate_execution"), patch(
                "core.slicer_execution.validate_engine_selection", return_value={}), patch(
                "core.slicer_execution._check_profile_integrity",
                side_effect=[machine, incompatible, process, machine, compatible, process]):
            with self.assertRaisesRegex(SlicerExecutionError, "Choose a matching filament preset"):
                validate_scheduling(job, {"snapmakerorca": {}})
            self.assertTrue(validate_scheduling(job, {"snapmakerorca": {}}))

    @patch("core.slicer_snapmaker_adapter.apply_process_overrides",
           side_effect=lambda raw, overrides: raw)
    @patch("core.slicer_snapmaker_adapter.apply_orca_job_overrides",
           side_effect=lambda process, filament, *args, **kwargs: (process, filament))
    def test_empty_annotations_are_not_misclassified_as_native_paint(self, _orca, _process):
        edited = {
            "colour_paint": {"version": 2, "regions": [], "faces": {}},
            "support_paint": {"version": 2, "regions": []},
            "seam_paint": {"version": 2, "regions": []},
            "fuzzy_skin_paint": {"version": 2, "regions": []},
            "variable_layer_profile": {"version": 1, "bands": []},
            "modifier_volumes": [],
        }
        original = b'{"name":"Official U1 process"}'
        filament = b'{"name":"Official U1 PLA"}'
        self.assertEqual(prepare_job_profiles(
            engine="snapmakerorca", version="2.4.1",
            process=original, filament=filament, plate="default",
            plate_objects=[edited], process_overrides={}),
            (original, filament))

    @patch("core.slicer_execution.trusted_plate_dimensions", return_value=(220, 220))
    def test_snapmaker_verified_variable_layers_admitted_unpainted_only(self, _dimensions):
        from core.slicer_execution import _validate_plate_execution, SlicerExecutionError
        item = {
            "instance_id": "a", "asset_id": "mesh-a",
            "x_mm": 0, "y_mm": 0, "z_mm": 0,
            "rotation_deg": 0, "rotation_xyz_deg": [0, 0],
            "scale_percent": 100, "scale_xyz_percent": [100, 100, 100],
            "variable_layer_profile": {"version": 1, "bands": [
                {"from_mm": 2, "to_mm": 8, "layer_mm": 0.12},
                {"from_mm": 11, "to_mm": 17, "layer_mm": 0.24},
            ]},
        }
        job = SimpleNamespace(
            engine="snapmakerorca", engine_version="2.4.1",
            printer_profile_id="native-u1", printer_profile=SimpleNamespace(),
            printer_id="printer-u1", filament_profile_id="native-pla",
            settings={"plate_objects": [item]},
        )
        self.assertTrue(_validate_plate_execution(job))
        item["scale_percent"] = 110
        with self.assertRaisesRegex(SlicerExecutionError, "unscaled"):
            _validate_plate_execution(job)
        item["scale_percent"] = 100
        job.settings["multi_material_test"] = True
        with self.assertRaisesRegex(SlicerExecutionError, "Variable layer"):
            _validate_plate_execution(job)

    def test_real_u1_cli_process_requires_ephemeral_nozzle_vector(self):
        # Reproduces the official 2.4.1 SIGSEGV in normalize_fdm:
        # wipe_tower_filament is in the native process, but nozzle_diameter
        # is only declared in the selected U1 machine JSON.
        printer = json.dumps({
            "name": "Snapmaker U1 (0.4 nozzle)",
            "nozzle_diameter": ["0.4", "0.4", "0.4", "0.4"],
            "single_extruder_multi_material": "0",
        }).encode()
        process = b'{"type":"process","wipe_tower_filament":"0","wall_loops":"3"}'
        filament = b'{"type":"filament","name":"Snapmaker PLA Basic @U1"}'
        derived_process, derived_filament = prepare_native_cli_compatibility(
            printer, process, filament)
        self.assertEqual(
            json.loads(derived_process)["nozzle_diameter"], [0.4] * 4)
        self.assertEqual(derived_filament, filament)
        self.assertNotIn(b"nozzle_diameter", process)
        self.assertEqual(json.loads(derived_process)["wall_loops"], "3")

    def test_native_cli_nozzle_compat_does_not_rewrite_other_presets(self):
        printer = b'{"nozzle_diameter":["0.4","0.4"]}'
        process = b'{"wall_loops":"2"}'
        filament = b'{"filament_type":["PLA"]}'
        self.assertEqual(
            prepare_native_cli_compatibility(printer, process, filament),
            (process, filament))

    def test_native_cli_null_dereference_cannot_be_bypassed_with_unknown_machine(self):
        process = b'{"wipe_tower_filament":"0"}'
        for machine in (None, b'{}', b'{"nozzle_diameter":[]}',
                        b'{"nozzle_diameter":["nan"]}'):
            with self.subTest(machine=machine):
                with self.assertRaises(SnapmakerMappingError):
                    prepare_native_cli_compatibility(
                        machine, process, b'{"type":"filament"}')

    @patch("core.slicer_execution.trusted_plate_dimensions", return_value=(220, 220))
    @patch("core.slicer_bed_dimensions.resolved_native_profile", return_value=(
        b'{"printable_area":["0.5x1","270.5x1","270.5x271","0.5x271"]}'))
    def test_workbench_admits_ordinary_single_filament_plate_edits(self, _resolved, _dimensions):
        from core.slicer_execution import _validate_plate_execution
        plate = [
            {"instance_id": "a", "asset_id": "source-a", "x_mm": -35,
             "y_mm": 0, "z_mm": 0, "rotation_deg": 0,
             "scale_percent": 100, "scale_xyz_percent": [100, 100, 100],
             "rotation_xyz_deg": [0, 0]},
            {"instance_id": "b", "asset_id": "source-b", "x_mm": 35,
             "y_mm": 0, "z_mm": 0, "rotation_deg": 90,
             "scale_percent": 100, "scale_xyz_percent": [100, 100, 100],
             "rotation_xyz_deg": [0, 0]},
        ]
        job = SimpleNamespace(
            engine="snapmakerorca", engine_version="2.4.1",
            printer_profile_id="native-u1",
            printer_profile=SimpleNamespace(engine="snapmakerorca", kind="printer"),
            printer_id="printer-u1", filament_profile_id="native-pla",
            settings={"plate_objects": plate},
        )
        self.assertTrue(_validate_plate_execution(job))
        job.settings["plate_objects"][1]["process_overrides"] = {
            "wall_loops": 5, "sparse_infill_density": 37}
        self.assertTrue(_validate_plate_execution(job))

    @patch("core.slicer_execution.trusted_plate_dimensions", return_value=(220, 220))
    def test_workbench_rejects_unqualified_u1_multitool_and_tower_controls(self, _dimensions):
        from core.slicer_execution import (
            _validate_plate_execution, SlicerExecutionError,
        )
        job = SimpleNamespace(
            engine="snapmakerorca", engine_version="2.4.1",
            printer_profile_id="native-u1", printer_id="printer-u1",
            filament_profile_id="native-pla",
            settings={"plate_objects": [{"instance_id": "a", "asset_id": "source-a",
                      "x_mm": 0, "y_mm": 0, "z_mm": 0,
                      "rotation_deg": 0, "scale_percent": 100,
                      "scale_xyz_percent": [100, 100, 100],
                      "rotation_xyz_deg": [0, 0]}]},
        )
        job.settings["multi_material_test"] = True
        with self.assertRaisesRegex(SlicerExecutionError, "two to 200 objects"):
            _validate_plate_execution(job)
        job.settings.pop("multi_material_test")
        job.settings["prime_tower"] = {"x": 60, "y": 60}
        with self.assertRaisesRegex(SlicerExecutionError, "only for offline"):
            _validate_plate_execution(job)

    @patch("core.slicer_execution.trusted_plate_dimensions", return_value=(220, 220))
    def test_snapmaker_tower_uses_existing_native_position_bounds(self, dimensions):
        from core.slicer_execution import (
            _apply_orca_prime_tower_position, SlicerExecutionError)
        native = b'{"prime_tower_width":"35","enable_prime_tower":"1"}'
        printer = SimpleNamespace(engine="snapmakerorca", kind="printer")
        result = json.loads(_apply_orca_prime_tower_position(
            native, {"x": 45, "y": 25}, printer))
        self.assertEqual(result["wipe_tower_x"], ["45"])
        self.assertEqual(result["wipe_tower_y"], ["25"])
        self.assertNotIn("wipe_tower_x", json.loads(native))
        with self.assertRaisesRegex(SlicerExecutionError, "Invalid prime tower"):
            _apply_orca_prime_tower_position(
                native, {"x": 210, "y": 25}, printer)
        with self.assertRaisesRegex(SlicerExecutionError, "Invalid prime tower"):
            _apply_orca_prime_tower_position(
                native, {"x": float("nan"), "y": 25}, printer)

    def test_native_u1_four_tool_palette_preserves_owner_selected_compatible_profiles(self):
        printer = b'{"name":"Snapmaker U1 (0.4 nozzle)","nozzle_diameter":["0.4","0.4","0.4","0.4"],"single_extruder_multi_material":"0"}'
        process = b'{"type":"process","wipe_tower_filament":"0"}'
        filament = b'{"name":"Snapmaker PLA Basic @U1","compatible_printers":["Snapmaker U1 (0.4 nozzle)"]}'
        source = tuple(filament for _ in range(4))
        result = prepare_native_multitool_palette(printer, process, source)
        self.assertEqual(len(result), 4)
        self.assertEqual(result, source)
        self.assertTrue(all(item is filament for item in result))
        self.assertNotIn(b'nozzle_diameter', filament)

    @patch("core.slicer_execution.plan_native_multimaterial")
    @patch("core.slicer_execution.resolved_native_profile")
    @patch("core.slicer_execution.trusted_plate_dimensions", return_value=(220,220))
    def test_exact_single_native_u1_colour_component_is_admitted_only_offline(
            self, _bed, native, routing):
        from core.slicer_execution import _validate_plate_execution, SlicerExecutionError
        native.return_value = b'{"name":"Snapmaker U1 (0.4 nozzle)","nozzle_diameter":["0.4","0.4","0.4","0.4"],"single_extruder_multi_material":"0"}'
        item = {
            "instance_id": "u1-cube", "asset_id": "cube-source",
            "x_mm": 0, "y_mm": 0, "z_mm": 0,
            "rotation_deg": 0, "rotation_xyz_deg": [0,0],
            "scale_percent": 100, "scale_xyz_percent": [100,100,100],
            "material_slot": {"slot_id":"head-0","slot_index":0,
                "printer_id":"11111111-1111-4111-8111-111111111111"},
            "colour_paint": {"version":2, "signature":"12:aabbccdd",
                "palette":[
                    {"label":"Head 0", "color":"#666666"},
                    {"label":"Head 1", "color":"#FFCC00"}],
                "regions":[{"slot":1,"patches":[{"face":4,"polygon":[
                    [-10,-10,2],[-10,-10,12],[10,-10,12]]}]}]},
        }
        job = SimpleNamespace(
            engine="snapmakerorca",engine_version="2.4.1",
            printer_profile=SimpleNamespace(),printer_profile_id="native-u1",
            printer_id="11111111-1111-4111-8111-111111111111",
            filament_profile_id="native-pla",
            settings={"plate_objects":[item],"multi_material_test":True},
        )
        routing.return_value = ("independent_toolheads",
                                {"head-0":0,"head-1":1},())
        self.assertTrue(_validate_plate_execution(job))
        item["support_paint"]={"version":2,"regions":[{"slot":0}]}
        with self.assertRaises(SlicerExecutionError):
            _validate_plate_execution(job)
        item.pop("support_paint")
        item["process_overrides"]={"wall_loops":3, "sparse_infill_density":37}
        self.assertTrue(_validate_plate_execution(job))
        item["process_overrides"]["top_shell_layers"] = 4
        with self.assertRaises(SlicerExecutionError):
            _validate_plate_execution(job)
        item.pop("process_overrides")
        job.settings["multi_material_test"]=False
        with self.assertRaises(SlicerExecutionError):
            _validate_plate_execution(job)

    def test_native_support_object_control_preserves_explicit_support_paint(self):
        from core.slicer_execution import _validate_plate_execution, SlicerExecutionError
        from unittest.mock import patch
        item = {"instance_id":"u1-support", "asset_id":"source", "x_mm":0,"y_mm":0,
                "z_mm":0,"rotation_deg":0,"rotation_xyz_deg":[0,0],
                "scale_percent":100,"scale_xyz_percent":[100,100,100],
                "process_overrides":{"enable_support":"0"}}
        job = SimpleNamespace(engine="snapmakerorca",engine_version="2.4.1",
            printer_profile=SimpleNamespace(),printer_profile_id="profile",
            printer_id="printer",filament_profile_id="filament",
            settings={"plate_objects":[item]})
        with patch("core.slicer_execution.trusted_plate_dimensions",return_value=(220,220)):
            self.assertTrue(_validate_plate_execution(job))
        item["process_overrides"]["enable_support"] = 0
        with self.assertRaisesRegex(SlicerExecutionError,"Invalid native per-object"):
            _validate_plate_execution(job)
        item["process_overrides"]["enable_support"] = "0"
        item["support_paint"] = {"version":2,"regions":[{"slot":0}]}
        with self.assertRaisesRegex(SlicerExecutionError,"cannot be disabled"):
            _validate_plate_execution(job)

    def test_palette_adapter_is_profile_driven_for_future_independent_nozzles(self):
        printer = json.dumps({
            "name": "Native six-tool test fixture",
            "nozzle_diameter": ["0.4"] * 6,
            "single_extruder_multi_material": "0",
        }).encode()
        raw = b'{"compatible_printers":["Native six-tool test fixture"]}'
        palette = prepare_native_multitool_palette(
            printer, b"{}", tuple(raw for _ in range(6)))
        self.assertEqual(palette, (raw,) * 6)
        self.assertTrue(all(value is raw for value in palette))
        # This only tests the adapter. Slice admission must still demand
        # separate real-binary evidence before enabling six physical tools.

    def test_native_u1_palette_rejects_different_machine_presets_and_excess_tools(self):
        printer = b'{"name":"Snapmaker U1 (0.4 nozzle)","nozzle_diameter":["0.4","0.4","0.4","0.4"],"single_extruder_multi_material":"0"}'
        filament = b'{"compatible_printers":["Snapmaker A350 (0.4 nozzle)"]}'
        with self.assertRaisesRegex(SnapmakerMappingError, "not compatible"):
            prepare_native_multitool_palette(printer, b"{}", (filament, filament))
        with self.assertRaisesRegex(SnapmakerMappingError, "nozzle topology"):
            prepare_native_multitool_palette(printer, b"{}", (b"{}",) * 5)
        with self.assertRaisesRegex(SnapmakerMappingError, "machine"):
            prepare_native_multitool_palette(
                b'{"name":"Snapmaker U1","nozzle_diameter":["0.4"]}',
                b"{}", (b"{}", b"{}"))

    @patch("core.slicer_execution.plan_native_multimaterial")
    @patch("core.slicer_execution.resolved_native_profile")
    @patch("core.slicer_execution.independent_plate_geometry", return_value=(270, 270, (0.5, 1), ()))
    @patch("core.slicer_execution.trusted_plate_dimensions", return_value=(220, 220))
    def test_multi_tool_admission_follows_native_profile_count_not_bay_number(
            self, _dimensions, _independent, native, routing):
        from core.slicer_execution import _validate_plate_execution, SlicerExecutionError
        native.return_value = b'{"name":"Snapmaker U1 (0.4 nozzle)","nozzle_diameter":["0.4","0.4","0.4","0.4"],"single_extruder_multi_material":"0"}'
        objects = [{
            "instance_id": str(i), "asset_id": str(i),
            "material_slot": {
                "printer_id": "printer-u1",
                "slot_id": "real-slot-" + str(i),
                "slot_index": 10 + i,
            },
            "x_mm": i * 35, "y_mm": 0,
            "z_mm": 0, "rotation_deg": 0,
            "rotation_xyz_deg": [0, 0], "scale_percent": 100,
            "scale_xyz_percent": [100, 100, 100],
        } for i in range(4)]
        job = SimpleNamespace(
            engine="snapmakerorca", engine_version="2.4.1",
            owner=None, owner_id=5,
            printer_profile=SimpleNamespace(),
            printer_profile_id="native-u1", printer_id="printer-u1",
            filament_profile_id="native-pla",
            settings={"plate_objects": objects, "multi_material_test": True},
        )
        routing.return_value = (
            "independent_toolheads", {row["material_slot"]["slot_id"]: i
                                     for i, row in enumerate(objects)}, ())
        self.assertTrue(_validate_plate_execution(job))
        # Real U1 binary A/B evidence now qualifies mixing model-local
        # wall/infill and independent native material selection offline.
        objects[0]["process_overrides"] = {
            "wall_loops": 2, "sparse_infill_density": 15}
        objects[1]["process_overrides"] = {
            "wall_loops": 5, "sparse_infill_density": 37}
        self.assertTrue(_validate_plate_execution(job))
        objects[1]["process_overrides"]["top_shell_layers"] = 4
        with self.assertRaisesRegex(SlicerExecutionError, "wall and infill"):
            _validate_plate_execution(job)
        objects[1]["process_overrides"].pop("top_shell_layers")
        job.settings["prime_tower"] = {"x": 45, "y": 25}
        self.assertTrue(_validate_plate_execution(job))
        job.settings["flush_settings"] = {}
        with self.assertRaisesRegex(SlicerExecutionError, "custom flushing"):
            _validate_plate_execution(job)
        del job.settings["flush_settings"]
        del job.settings["prime_tower"]
        # Never map four logical heads by comparing source slot_index to 0..3.
        self.assertGreaterEqual(routing.call_count, 4)
        routing.return_value = ("independent_toolheads",
                                {str(i): i for i in range(5)}, ())
        with self.assertRaisesRegex(SlicerExecutionError, "two to four"):
            _validate_plate_execution(job)
        routing.return_value = ("single_nozzle_changer", {"a": 0, "b": 1}, ())
        with self.assertRaisesRegex(SlicerExecutionError, "independent toolheads"):
            _validate_plate_execution(job)

    @patch("core.slicer_execution.trusted_plate_dimensions", return_value=(220, 220))
    def test_snapmaker_verified_single_model_native_infill_modifier_is_admitted(self, _dimensions):
        from core.slicer_execution import _validate_plate_execution
        volume = {
            "id": "a816b5b8-8f50-4e49-8440-fc66374cb4d5",
            "shape": "box", "width_mm": 24, "depth_mm": 24,
            "height_mm": 12, "x_mm": 0, "y_mm": 0, "z_mm": 10,
            "settings": {"sparse_infill_density": 50},
        }
        model = {
            "instance_id": "a", "asset_id": "source-a",
            "x_mm": 0, "y_mm": 0, "z_mm": 0,
            "rotation_deg": 0, "scale_percent": 100,
            "rotation_xyz_deg": [0, 0],
            "scale_xyz_percent": [100, 100, 100],
            "modifier_volumes": [volume],
        }
        job = SimpleNamespace(
            engine="snapmakerorca", engine_version="2.4.1",
            printer_id="u1", printer_profile_id="machine",
            printer_profile=SimpleNamespace(),
            filament_profile_id="pla",
            settings={"plate_objects": [model]},
        )
        self.assertTrue(_validate_plate_execution(job))
        from core.slicer_snapmaker_adapter import prepare_job_profiles
        with patch("core.slicer_snapmaker_adapter.apply_orca_job_overrides",
                   side_effect=lambda process, filament, *args, **kwargs: (process, filament)), patch(
                   "core.slicer_snapmaker_adapter.apply_process_overrides",
                   side_effect=lambda process, values: process):
            self.assertEqual(
                prepare_job_profiles(
                    engine="snapmakerorca", version="2.4.1",
                    process=b'{"name":"process"}',
                    filament=b'{"name":"PLA"}', plate="default",
                    plate_objects=[model], process_overrides={}),
                (b'{"name":"process"}', b'{"name":"PLA"}'),
            )

        model["modifier_volumes"][0]["shape"] = "cylinder"
        self.assertTrue(_validate_plate_execution(job))
        model["modifier_volumes"][0]["shape"] = "sphere"
        from core.slicer_execution import SlicerExecutionError
        self.assertTrue(_validate_plate_execution(job))
        model["modifier_volumes"][0]["shape"] = "box"
        model["modifier_volumes"][0]["kind"] = "negative"
        model["modifier_volumes"][0]["settings"] = {}
        # The official v2.4.1 U1 CLI now proves genuine subtraction of
        # an independent world-space box, without authorising printer upload.
        model["modifier_volumes"][0].update({
            "coordinate_space": "world",
            "rotation_xyz_deg": [0, 0, 0],
            "scale_xyz_percent": [100, 100, 100],
        })
        self.assertTrue(_validate_plate_execution(job))
        model["modifier_volumes"][0]["shape"] = "cylinder"
        self.assertTrue(_validate_plate_execution(job))
        model["modifier_volumes"][0]["shape"] = "sphere"
        self.assertTrue(_validate_plate_execution(job))
        model["modifier_volumes"][0]["shape"] = "box"
        model["modifier_volumes"][0]["rotation_xyz_deg"] = [0, 0, 30]
        self.assertTrue(_validate_plate_execution(job))
