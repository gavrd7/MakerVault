import base64
from io import BytesIO
import json
from pathlib import Path
from threading import BoundedSemaphore
import unittest
from unittest.mock import Mock, patch

from backend.core.slicer_cura_preview_contract import PREVIEW_OPT_IN
from slicer_worker import cura_preview_service as preview
from slicer_worker import service
from slicer_worker.runner import WorkerError

TOKEN = "w" * 40
STL = (Path(__file__).parents[1] / "fixtures" / "tetrahedron.stl").read_bytes()
SELECTION = {
    "version": "5.14.0", "machine": "creality_ender3",
    "quality": "quality/creality/base/base_global_super.inst.cfg",
    "material": "materials/eryone_pla.xml.fdm_material",
}
WIRE = dict(SELECTION, scope=preview.PREVIEW_SCOPE, receipt="a" * 64,
            model=base64.b64encode(STL).decode("ascii"))


class CuraPreviewTransportTests(unittest.TestCase):
    def request(self, changes=None, *, auth=TOKEN, enabled=True, uid=preview.WORKER_UID,
                slot=None, path="/v1/cura-preview", sandboxed=True):
        raw = json.dumps(dict(WIRE, **(changes or {}))).encode()
        handler = service.Handler.__new__(service.Handler)
        handler.path = path
        handler.headers = {"Content-Length": str(len(raw)), "Authorization": "Bearer " + auth}
        handler.rfile = BytesIO(raw)
        handler.connection = Mock()
        handler._json = Mock()
        if slot is None:
            slot = BoundedSemaphore(1)
        with (patch.dict("os.environ", {PREVIEW_OPT_IN: "1" if enabled else "0",
                                       "SLICER_WORKER_TOKEN": TOKEN}),
              patch.object(preview.os, "geteuid", return_value=uid),
              patch.object(service, "SLICE_SLOT", slot),
              patch.object(service, "CURA_PREVIEW_SANDBOXED", sandboxed)):
            handler.do_POST()
        return handler._json.call_args.args

    @patch.object(preview, "_slice")
    def test_worker_user_and_bearer_are_required_before_model_decode(self, native):
        for opts, status in (({"enabled": False}, 404), ({"auth": "installer-token"}, 403),
                             ({"uid": 10002}, 404), ({"sandboxed": False}, 404)):
            self.assertEqual(self.request(**opts)[0], status)
        native.assert_not_called()

    @patch.object(preview, "_slice")
    def test_only_a_strict_preview_envelope_is_accepted(self, native):
        for bad in ({"scope": "print"}, {"extruders": 2}, {"machine": "../model"},
                    {"quality": "quality/../bad.inst.cfg"}, {"model": "!!!"},
                    {"material": "https://example.test/pla"}, {"receipt": "not-digest"}):
            with self.subTest(bad=bad):
                self.assertEqual(self.request(bad)[0], 422)
        native.assert_not_called()
        native.return_value = {"preview_only": True}
        self.assertEqual(self.request(), (200, {"preview_only": True}))
        native.assert_called_once_with(SELECTION, "a" * 64, STL)

    @patch.object(preview, "_slice", side_effect=preview.CuraFilamentDiameterError("private test detail"))
    def test_diameter_rejection_returns_only_fixed_reason(self, native):
        self.assertEqual(self.request(), (422, {"reason": "cura-filament-diameter"}))
        native.assert_called_once()

    def test_manual_painted_raft_and_tree_have_distinct_strict_scopes(self):
        request = {key: value for key, value in WIRE.items() if key != "model"}
        request.update(scope=preview.NOZZLE_MANUAL_RAFT_SCOPE, models=[WIRE["model"]],
                       variant_path="variants/creality/creality_ender3_0.4.inst.cfg",
                       variant_quality_path="quality/creality/base/base_0.4_PLA_standard.inst.cfg",
                       brush={"uv": "VQ==", "png": "UA==", "auto_supports": False},
                       plate_controls={"adhesion": "raft", "auto_supports": False})
        selected, _, models = preview._decode(json.dumps(request).encode(), preview.MAX_MODEL_BYTES)
        self.assertEqual(selected["_nozzle_plate_controls"], request["plate_controls"])
        self.assertEqual((selected["_nozzle_brush"], selected["_brush"], models),
                         ("support", (b"U", b"P", False), (STL,)))
        for change in (
            {"scope": preview.NOZZLE_MANUAL_TREE_SCOPE},
            {"scope": preview.NOZZLE_CONTROLS_SCOPE},
            {"brush": {**request["brush"], "auto_supports": True}},
            {"plate_controls": {**request["plate_controls"], "support_structure": "tree"}},
            {"plate_controls": {**request["plate_controls"], "support_placement": "buildplate"}},
            {"models": request["models"] * 2},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                preview._decode(json.dumps(dict(request, **change)).encode(), preview.MAX_MODEL_BYTES)

    def test_object_walls_only_travel_in_the_dedicated_model_ordered_scope(self):
        request = {key: value for key, value in WIRE.items() if key != "model"}
        request.update(scope=preview.OBJECT_WALL_SCOPE, models=[WIRE["model"]] * 2,
                       object_walls=[None, 5])
        selection, receipt, models = preview._decode(json.dumps(request).encode(), preview.MAX_MODEL_BYTES)
        self.assertEqual(selection["_object_walls"], [None, 5])
        self.assertEqual((receipt, models), ("a" * 64, (STL, STL)))
        for changes in ({"scope": preview.PLACED_SCOPE}, {"object_walls": [None, True]},
                        {"object_walls": [None, None]}, {"object_walls": [5]},
                        {"brush": {}}, {"cutters": []}, {"plate_controls": {}}, {"material_2": SELECTION["material"]}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                preview._decode(json.dumps(dict(request, **changes)).encode(), preview.MAX_MODEL_BYTES)

    def test_object_infill_requires_exact_nozzle_scope_and_ordered_finite_density(self):
        request = {key: value for key, value in WIRE.items() if key != "model"}
        request.update(scope=preview.NOZZLE_OBJECT_INFILL_SCOPE, models=[WIRE["model"]] * 2,
                       object_infill=[None, 0], object_walls=[None, 4],
                       variant_path="variants/creality/creality_ender3_0.4.inst.cfg",
                       variant_quality_path="quality/creality/base/base_0.4_PLA_standard.inst.cfg")
        selection, _, models = preview._decode(json.dumps(request).encode(), preview.MAX_MODEL_BYTES)
        self.assertEqual((selection["_object_infill"], selection["_object_walls"]), ([None, 0], [None, 4]))
        self.assertEqual(models, (STL, STL))
        for changes in ({"scope": preview.NOZZLE_OBJECT_WALL_SCOPE}, {"object_infill": [None, True]},
                        {"object_infill": [None, None]}, {"object_infill": [40]},
                        {"object_infill": [None, float("inf")]}, {"infill": {}},
                        {"brush": {}}, {"cutters": []}, {"plate_controls": {}}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                preview._decode(json.dumps(dict(request, **changes)).encode(), preview.MAX_MODEL_BYTES)

    def test_object_fuzzy_requires_native_nozzle_scope_and_strict_choices(self):
        request = {key: value for key, value in WIRE.items() if key != "model"}
        request.update(scope=preview.NOZZLE_OBJECT_FUZZY_SCOPE, models=[WIRE["model"]] * 2,
                       object_fuzzy=[True, None], object_support=[None, False],
                       variant_path="variants/creality/creality_ender3_0.4.inst.cfg",
                       variant_quality_path="quality/creality/base/base_0.4_PLA_standard.inst.cfg")
        decoded, _, _ = preview._decode(json.dumps(request).encode(), preview.MAX_MODEL_BYTES)
        self.assertEqual(decoded["_object_fuzzy"], [True, None])
        for changes in ({"scope": preview.NOZZLE_OBJECT_SUPPORT_SCOPE}, {"object_fuzzy": [1, None]},
                        {"object_fuzzy": [None, None]}, {"object_fuzzy": [True]}, {"brush": {}}, {"cutters": []}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                preview._decode(json.dumps(dict(request, **changes)).encode(), preview.MAX_MODEL_BYTES)

    def test_object_support_wire_keeps_false_and_inherit_distinct(self):
        request = {key: value for key, value in WIRE.items() if key != "model"}
        request.update(scope=preview.NOZZLE_OBJECT_SUPPORT_SCOPE, models=[WIRE["model"]] * 2,
                       object_support=[None, False], object_walls=[4, None], object_infill=[0, None],
                       plate_controls={"auto_supports": True, "adhesion": "brim"},
                       variant_path="variants/creality/creality_ender3_0.4.inst.cfg",
                       variant_quality_path="quality/creality/base/base_0.4_PLA_standard.inst.cfg")
        selected, _, models = preview._decode(json.dumps(request).encode(), preview.MAX_MODEL_BYTES)
        self.assertEqual(selected["_object_support"], [None, False])
        self.assertEqual(selected["_object_walls"], [4, None])
        self.assertEqual(selected["_object_infill"], [0, None])
        self.assertEqual(selected["_nozzle_plate_controls"], request["plate_controls"])
        self.assertEqual(models, (STL, STL))
        for changes in ({"object_support": [None, None]}, {"object_support": [0, None]},
                        {"object_support": [True]}, {"variant_path": None}, {"brush": {}},
                        {"scope": preview.NOZZLE_CONTROLS_SCOPE}, {"cutters": []}, {"model_adhesion": "brim"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                preview._decode(json.dumps(dict(request, **changes)).encode(), preview.MAX_MODEL_BYTES)

    @patch.object(preview, "_slice")
    def test_preview_shares_the_worker_slot_and_slot_recovers_after_failure(self, native):
        slot = BoundedSemaphore(1)
        self.assertTrue(slot.acquire(False))
        self.assertEqual(self.request(slot=slot)[0], 429)
        native.assert_not_called()
        slot.release()
        native.side_effect = WorkerError("receipt mismatch")
        self.assertEqual(self.request(slot=slot)[0], 422)
        self.assertTrue(slot.acquire(False))

    @patch.object(preview, "run_qualified_cura_offline")
    def test_same_runtime_receipt_is_pinned_and_scratch_is_destroyed(self, native):
        retained = []
        def run(root, version, scratch, **kwargs):
            self.assertEqual((scratch / "input.stl").read_bytes(), STL)
            self.assertEqual(root, preview.ENGINE_STORE / "cura-versions")
            self.assertEqual(kwargs["_preview_receipt"], "a" * 64)
            self.assertEqual(kwargs["material_paths"], {0: SELECTION["material"]})
            retained.append(scratch)
            gcode = b";TYPE:WALL-OUTER\nG1 X10 Y10 E2\n"
            (scratch / "output.gcode").write_bytes(gcode)
            return {"bytes": len(gcode), "candidate_only": True,
                    "source_receipt_sha256": "a" * 64}
        native.side_effect = run
        result = preview._slice(SELECTION, "a" * 64, STL)
        self.assertTrue(result["preview_only"])
        self.assertFalse(retained[0].exists())
        self.assertEqual(result["machine"], SELECTION["machine"])

    @patch.object(preview, "gcode_output_budget", return_value=128)
    @patch.object(preview, "run_qualified_cura_offline")
    def test_oversized_native_output_has_an_actionable_reason_and_no_partial_output(self, native, budget):
        def run(_root, _version, scratch, **_options):
            (scratch / "output.gcode").write_bytes(b"G1 X1 Y1\n" * 16)
            return {"bytes": 144, "candidate_only": True, "source_receipt_sha256": "a" * 64}

        native.side_effect = run
        self.assertEqual(self.request(), (422, {"reason": "cura-output-budget"}))

    @patch.object(preview, "run_qualified_cura_offline")
    def test_image_service_never_starts_native_for_extreme_model_coordinates(self, native):
        invalid = STL.replace(b"vertex 10", b"vertex 10000", 1)
        self.assertNotEqual(invalid, STL)
        with self.assertRaises(ValueError):
            preview._slice(SELECTION, "a" * 64, invalid)
        native.assert_not_called()

    def test_manual_support_cutter_wire_is_distinct_and_has_no_auto_or_other_edits(self):
        request = {key: value for key, value in WIRE.items() if key != "model"}
        request.update(scope=preview.SUPPORT_CUTTER_PLACED_SCOPE, models=[WIRE["model"]],
                       cutters=[WIRE["model"]], brush={"uv": "YQ==", "png": "Yg=="})
        selection, receipt, models = preview._decode(json.dumps(request).encode(), preview.MAX_MODEL_BYTES)
        self.assertEqual((receipt, models), ("a" * 64, (STL,)))
        self.assertEqual(selection["_cutter_brush"], "support")
        self.assertEqual(selection["_cutters"], (STL,))
        for changes in ({"cutters": [WIRE["model"]] * 2},
                        {"brush": dict(request["brush"], auto_supports=True)},
                        {"variant_path": "variants/creality/nozzle.inst.cfg"},
                        {"infill": {"model": WIRE["model"], "density": 100}},
                        {"material_2": SELECTION["material"]},
                        {"models": [WIRE["model"]] * 2}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                preview._decode(json.dumps(dict(request, **changes)).encode(), preview.MAX_MODEL_BYTES)

    def test_automatic_support_cutter_requires_explicit_support_and_closed_scope(self):
        for mode in ("auto_blocker", "auto_enforcer"):
            with self.subTest(mode=mode):
                self._verify_auto_support_cutter_wire(mode)

    def _verify_auto_support_cutter_wire(self, mode):
        request = {key: value for key, value in WIRE.items() if key != "model"}
        request.update(scope=preview.SUPPORT_CUTTER_WIRE_SCOPES[mode][0], models=[WIRE["model"]],
                       cutters=[WIRE["model"]], brush={"uv": "YQ==", "png": "Yg==", "auto_supports": True})
        selection, receipt, models = preview._decode(json.dumps(request).encode(), preview.MAX_MODEL_BYTES)
        self.assertEqual((receipt, models), ("a" * 64, (STL,)))
        self.assertEqual(selection["_cutter_brush"], mode)
        self.assertEqual(selection["_cutters"], (STL,))
        self.assertIs(selection["_brush"][2], True)
        for changes in ({"brush": dict(request["brush"], auto_supports=False)},
                        {"brush": {"uv": "YQ==", "png": "Yg=="}},
                        {"scope": preview.SUPPORT_CUTTER_PLACED_SCOPE},
                        {"variant_path": "variants/creality/nozzle.inst.cfg"},
                        {"cutters": [WIRE["model"]] * 2},
                        {"infill": {"model": WIRE["model"], "density": 50}}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                preview._decode(json.dumps(dict(request, **changes)).encode(), preview.MAX_MODEL_BYTES)

    def test_explicit_nozzle_manual_support_cutter_binds_both_variant_resources(self):
        request = {key: value for key, value in WIRE.items() if key != "model"}
        request.update(scope=preview.NOZZLE_SUPPORT_CUTTER_SCOPE, models=[WIRE["model"]],
                       cutters=[WIRE["model"]], brush={"uv": "YQ==", "png": "Yg=="},
                       variant_path="variants/creality/creality_ender3_0.6.inst.cfg",
                       variant_quality_path="quality/creality/base/base_0.6_PLA_standard.inst.cfg")
        selection, receipt, models = preview._decode(json.dumps(request).encode(), preview.MAX_MODEL_BYTES)
        self.assertEqual((receipt, models), ("a" * 64, (STL,)))
        self.assertEqual(selection["_cutter_brush"], "support")
        self.assertEqual(selection["_nozzle_brush"], "support")
        self.assertEqual(selection["variant_path"], request["variant_path"])
        self.assertEqual(selection["variant_quality_path"], request["variant_quality_path"])
        for changes in ({"variant_path": None}, {"variant_quality_path": None},
                        {"brush": dict(request["brush"], auto_supports=True)},
                        {"model_adhesion": "brim"}, {"plate_controls": {}},
                        {"scope": preview.NOZZLE_SUPPORT_SCOPE}, {"scope": preview.SUPPORT_CUTTER_PLACED_SCOPE}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                preview._decode(json.dumps(dict(request, **changes)).encode(), preview.MAX_MODEL_BYTES)

    def test_larger_primitive_budgets_remain_independent_and_bounded(self):
        from backend.core.slicer_cura_preview_contract import (
            MAX_CURA_INFILL_MODIFIER_FACES, MAX_CURA_ROUNDED_CUTTER_FACES, MIXED_VOLUME_PLACED_SCOPE,
        )

        raw = b"x" * (84 + 50 * MAX_CURA_ROUNDED_CUTTER_FACES)
        cutter = base64.b64encode(raw).decode("ascii")
        wire = {key: value for key, value in WIRE.items() if key != "model"}
        wire.update(scope=preview.CUTTER_PLACED_SCOPE, models=[WIRE["model"]], cutters=[cutter])
        selection, _, _ = preview._decode(json.dumps(wire).encode(), len(STL) + len(raw))
        self.assertEqual(selection["_cutters"], (raw,))
        with self.assertRaisesRegex(ValueError, "oversized"):
            preview._decode(json.dumps(wire).encode(), len(STL) + len(raw) - 1)
        mixed = dict(wire, scope=MIXED_VOLUME_PLACED_SCOPE, infill={"model": WIRE["model"], "density": 80})
        seam = dict(wire, scope=preview.SEAM_CUTTER_PLACED_SCOPE, brush={"uv": "YQ==", "png": "Yg=="})
        seam_selection, _, _ = preview._decode(json.dumps(seam).encode(), len(STL) + len(raw) + 2)
        self.assertEqual(seam_selection["_cutters"], (raw,))
        size = len(STL) * 2 + len(raw)
        selection, _, _ = preview._decode(json.dumps(mixed).encode(), size)
        self.assertEqual(selection["_cutters"], (raw,))
        triple = dict(mixed, scope=preview.SEAM_MIXED_PLACED_SCOPE, brush=seam["brush"])
        triple_selection, _, _ = preview._decode(json.dumps(triple).encode(), size + 2)
        self.assertEqual(triple_selection["_cutters"], (raw,))
        for request in (mixed, triple):
            infill_mesh = b"m" * (84 + 50 * MAX_CURA_INFILL_MODIFIER_FACES)
            current = dict(request, infill=dict(mixed["infill"], model=base64.b64encode(infill_mesh).decode("ascii")),
                           cutters=[WIRE["model"]])
            exact_budget = 2 * len(STL) + 2 + len(infill_mesh)
            selected, _, _ = preview._decode(json.dumps(current).encode(), exact_budget)
            self.assertEqual(selected["_infill"], (infill_mesh, 80))
            oversized_infill = dict(current, infill=dict(current["infill"],
                                    model=base64.b64encode(infill_mesh + b"x").decode("ascii")))
            with self.subTest(scope=request["scope"]), self.assertRaisesRegex(ValueError, "oversized"):
                preview._decode(json.dumps(oversized_infill).encode(), exact_budget + 1)
        wire["cutters"] = [base64.b64encode(raw + b"x").decode("ascii")]
        with self.assertRaisesRegex(ValueError, "oversized"):
            preview._decode(json.dumps(wire).encode(), len(STL) + len(raw) + 1)

    def test_nozzle_scope_requires_both_native_selectors_and_disallows_other_controls(self):
        wire = {key: value for key, value in WIRE.items() if key != "model"}
        wire.update(scope=preview.NOZZLE_PLACED_SCOPE, models=[WIRE["model"]],
                    variant_path="variants/creality/creality_ender3_0.6.inst.cfg",
                    variant_quality_path="quality/creality/base/base_0.6_PLA_standard.inst.cfg")
        selection, receipt, models = preview._decode(json.dumps(wire).encode(), len(STL))
        self.assertEqual((receipt, models), ("a" * 64, (STL,)))
        self.assertEqual(selection["variant_quality_path"], wire["variant_quality_path"])
        for bad in ({"scope": preview.PLACED_SCOPE}, {"supports": False}, {"material_2": wire["material"]},
                    {"variant_path": "variants/./unsafe.inst.cfg"}, {"variant_quality_path": None},
                    {"models": [WIRE["model"]] * 3}, {"variant_quality_path": "quality/" + "a" * 241}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                preview._decode(json.dumps(wire | bad).encode(), 2 * len(STL))

    def test_painted_model_adhesion_wire_has_one_exact_mode_and_model(self):
        wire = {key: value for key, value in WIRE.items() if key != "model"}
        wire.update(models=[WIRE["model"]], variant_path="variants/tool.inst.cfg",
                    variant_quality_path="quality/tool.inst.cfg", model_adhesion="none",
                    brush={"uv": "eA==", "png": "eQ==", "auto_supports": True})
        for mode in ("seam", "support", "seam+support"):
            payload = dict(wire, scope=preview.NOZZLE_BRUSH_ADHESION_SCOPES[mode])
            selections, _, _ = preview._decode(json.dumps(payload).encode(), len(STL) + 2)
            self.assertEqual(selections["_nozzle_brush"], mode)
            self.assertEqual(selections["_nozzle_brush_adhesion"], "none")
            self.assertEqual(selections["_brush"], (b"x", b"y", True))
        for change in (
            {"brush": dict(wire["brush"], auto_supports=1)},
            {"scope": preview.NOZZLE_BRUSH_SCOPES["support"]}, {"model_adhesion": "raft"},
            {"models": [WIRE["model"]] * 2}, {"plate_controls": {"adhesion": "none", "auto_supports": True}},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                preview._decode(json.dumps(payload | change).encode(), 2 * len(STL) + 2)

    @patch.object(preview, "run_qualified_cura_offline")
    def test_prepared_nozzle_response_requires_exact_verified_result(self, run):
        selectors = {"variant_path": "variants/model.inst.cfg",
                     "variant_quality_path": "quality/model.inst.cfg"}
        nozzle = {"resource": selectors["variant_path"], "sha256": "b" * 64, "diameter_mm": .6,
                  "tool_quality_resource": selectors["variant_quality_path"], "tool_quality_sha256": "c" * 64}
        source = nozzle

        def native(_root, _version, scratch, **kwargs):
            self.assertEqual(kwargs["_placed_models"], (STL,))
            self.assertTrue(kwargs["_prepared_nozzle"])
            self.assertEqual(kwargs["_preview_receipt"], "a" * 64)
            self.assertEqual({key: kwargs[key] for key in selectors}, selectors)
            payload = b";FLAVOR:Marlin"
            (scratch / "output.gcode").write_bytes(payload)
            return {"bytes": len(payload), "source_receipt_sha256": "a" * 64,
                    "candidate_only": True, "profile_sources": {"nozzle": source}}

        run.side_effect = native
        expected = preview._slice(SELECTION | selectors, "a" * 64, (STL,))
        self.assertEqual((expected["scope"], expected["nozzle"]), (preview.NOZZLE_PLACED_SCOPE, nozzle))
        for change in ({"resource": "variants/other.inst.cfg"}, {"diameter_mm": float("nan")},
                       {"tool_quality_resource": "quality/other.inst.cfg"}, {"sha256": None}, {"unknown": True}):
            source = nozzle | change
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "lost signed profile provenance"):
                preview._slice(SELECTION | selectors, "a" * 64, (STL,))

    def test_prepared_scope_is_distinct_and_bounds_all_model_bytes_together(self):
        from backend.core.slicer_cura_preview_contract import PLACED_SCOPE, MAX_PLATE_MODELS
        wire = {key:value for key,value in WIRE.items() if key != "model"}
        wire["scope"] = PLACED_SCOPE
        wire["models"] = [WIRE["model"], WIRE["model"]]
        self.assertEqual(preview._decode(json.dumps(wire).encode(), 2 * len(STL))[2], (STL, STL))
        with self.assertRaises(ValueError):
            preview._decode(json.dumps(wire).encode(), 2 * len(STL) - 1)
        wire["models"] = [WIRE["model"]] * (MAX_PLATE_MODELS + 1)
        with self.assertRaises(ValueError):
            preview._decode(json.dumps(wire).encode(), (MAX_PLATE_MODELS + 1) * len(STL))

    def test_only_tool_assignable_scope_admits_explicit_assignments(self):
        from backend.core.slicer_cura_preview_contract import DUAL_PLACED_SCOPE, PLACED_SCOPE
        request = {key: value for key, value in WIRE.items() if key != "model"}
        request.update(scope=DUAL_PLACED_SCOPE, models=[WIRE["model"]] * 2,
                       material_2="materials/second.xml.fdm_material", tools=[1, 0])
        raw = json.dumps(request).encode()
        selection, _, models = preview._decode(raw, 2 * len(STL))
        self.assertEqual(selection["tools"], [1, 0])
        self.assertEqual(models, (STL, STL))
        for size in (3, 12):
            many_tools = [0] * (size - 1) + [1]
            many = dict(request, models=[WIRE["model"]] * size, tools=many_tools)
            result = preview._decode(json.dumps(many).encode(), size * len(STL))
            self.assertEqual(result[0]["tools"], many_tools)
            self.assertEqual(len(result[2]), size)
        shared = dict(request, material_2=request["material"])
        same, _, _ = preview._decode(json.dumps(shared).encode(), 2 * len(STL))
        self.assertEqual(same["material"], same["material_2"])
        self.assertEqual(same["tools"], [1, 0])
        for tools in ([0], [1], [0, 0], [1, 1]):
            single = dict(request, models=[WIRE["model"]] * len(tools), tools=tools)
            result = preview._decode(json.dumps(single).encode(), 2 * len(STL))
            self.assertEqual(result[0]["tools"], tools)
        for updates in ({"tools": [0, 2]}, {"tools": [True, 0]},
                        {"material_2": "materials/../bad.xml.fdm_material"},
                        {"material_2": None}, {"models": [WIRE["model"]]}, {"scope": PLACED_SCOPE}):
            with self.subTest(updates=updates), self.assertRaises(ValueError):
                preview._decode(json.dumps(dict(request, **updates)).encode(), 2 * len(STL))

    @patch.object(preview, "run_qualified_cura_offline")
    def test_unassigned_tool_profile_is_not_bound_to_the_shared_bed(self, native):
        second = "materials/second.xml.fdm_material"
        selection = dict(SELECTION, material_2=second, tools=[1])

        def run(root, version, scratch, **kwargs):
            self.assertEqual(kwargs["material_paths"], {1: second})
            self.assertEqual(kwargs["_placed_tools"], (1,))
            gcode = b"T1\n;TYPE:WALL-OUTER\nG1 X10 Y10 E2\n"
            (scratch / "output.gcode").write_bytes(gcode)
            return {"bytes": len(gcode), "candidate_only": True, "source_receipt_sha256": "a" * 64,
                    "placed_tool_evidence": [{"tool": 1, "outer_wall_moves": 3}],
                    "placed_tool_offsets": ((0, 0), (22, 0))}

        native.side_effect = run
        result = preview._slice(selection, "a" * 64, (STL,))
        self.assertEqual(result["placed_tool_evidence"][0]["tool"], 1)

    def test_negative_preview_decodes_geometry_separately_and_rejects_other_scopes(self):
        wire = {key: value for key, value in WIRE.items() if key != "model"}
        wire.update(scope=preview.CUTTER_PLACED_SCOPE, models=[WIRE["model"]], cutters=[WIRE["model"]])
        selection, _, models = preview._decode(json.dumps(wire).encode(), 2 * len(STL))
        self.assertEqual(models, (STL,))
        self.assertEqual(selection["_cutters"], (STL,))
        for changes in ({"models": [WIRE["model"]] * 2}, {"cutters": []}, {"cutters": ["@@"]},
                        {"cutters": [WIRE["model"]] * 3}, {"scope": preview.PLACED_SCOPE}, {"tools": [0]}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                preview._decode(json.dumps(dict(wire, **changes)).encode(), 3 * len(STL))
        with self.assertRaises(ValueError):
            preview._decode(json.dumps(wire).encode(), 2 * len(STL) - 1)

    def test_infill_preview_accepts_only_bounded_density_and_a_single_primitive(self):
        wire = {key: value for key, value in WIRE.items() if key != "model"}
        wire.update(scope=preview.INFILL_PLACED_SCOPE, models=[WIRE["model"]],
                    infill={"model": WIRE["model"], "density": 60})
        selection, _, models = preview._decode(json.dumps(wire).encode(), 2 * len(STL))
        self.assertEqual((models, selection["_infill"]), ((STL,), (STL, 60)))
        for percent in (True, None, 0.001, -1, 101, "50"):
            invalid = dict(wire, infill=dict(wire["infill"], density=percent))
            with self.subTest(percent=percent), self.assertRaises(ValueError):
                preview._decode(json.dumps(invalid).encode(), 2 * len(STL))
        with self.assertRaises(ValueError):
            preview._decode(json.dumps(dict(wire, cutters=[WIRE["model"]])).encode(), 3 * len(STL))

    def test_seam_infill_scope_shares_the_budget_and_excludes_cutters_supports_and_tools(self):
        wire = {key: value for key, value in WIRE.items() if key != "model"}
        pair = base64.b64encode(b"sample").decode()
        wire.update(scope=preview.INFILL_BRUSH_SCOPES["seam"], models=[WIRE["model"]],
                    infill={"model": WIRE["model"], "density": 80}, brush={"uv": pair, "png": pair})
        limit = 2 * len(STL) + 12
        selection, _, models = preview._decode(json.dumps(wire).encode(), limit)
        self.assertEqual((models, selection["_infill"], selection["_brush"]),
                         ((STL,), (STL, 80), (b"sample", b"sample", False)))
        with self.assertRaises(ValueError):
            preview._decode(json.dumps(wire).encode(), limit - 1)
        for bad in ({"cutters": [WIRE["model"]]}, {"material_2": SELECTION["material"]},
                    {"tools": [0]}, {"models": [WIRE["model"]] * 2},
                    {"brush": dict(wire["brush"], auto_supports=True)},
                    {"scope": preview.BRUSH_PLACED_SCOPE}, {"scope": preview.INFILL_PLACED_SCOPE}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                preview._decode(json.dumps(dict(wire, **bad)).encode(), 3 * len(STL))

    def test_support_infill_scope_binds_support_mode_and_allows_automatic_support(self):
        wire = {key: value for key, value in WIRE.items() if key != "model"}
        pair = base64.b64encode(b"sample").decode()
        wire.update(scope=preview.INFILL_BRUSH_SCOPES["support"], models=[WIRE["model"]],
                    infill={"model": WIRE["model"], "density": 80},
                    brush={"uv": pair, "png": pair, "auto_supports": True})
        for mode in ("support", "seam+support"):
            with self.subTest(mode=mode):
                selection, _, models = preview._decode(
                    json.dumps(dict(wire, scope=preview.INFILL_BRUSH_SCOPES[mode])).encode(), 2 * len(STL) + 12)
                self.assertEqual(models, (STL,))
                self.assertEqual(selection["_infill_brush"], mode)
                self.assertTrue(selection["_brush"][2])
        for bad in ({"scope": []}, {"cutters": [WIRE["model"]]}, {"material_2": SELECTION["material"]},
                    {"scope": preview.INFILL_BRUSH_SCOPES["seam"]}, {"scope": preview.BRUSH_PLACED_SCOPE}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                preview._decode(json.dumps(dict(wire, **bad)).encode(), 3 * len(STL))

    def test_seam_mixed_scope_requires_both_modifiers_and_no_automatic_support(self):
        wire = {key: value for key, value in WIRE.items() if key != "model"}
        pair = base64.b64encode(b"sample").decode()
        wire.update(scope=preview.SEAM_MIXED_PLACED_SCOPE, models=[WIRE["model"]],
                    cutters=[WIRE["model"]], infill={"model": WIRE["model"], "density": 80},
                    brush={"uv": pair, "png": pair})
        limit = 3 * len(STL) + 12
        selection, _, models = preview._decode(json.dumps(wire).encode(), limit)
        self.assertEqual((models, selection["_cutters"], selection["_infill"]),
                         ((STL,), (STL,), (STL, 80)))
        with self.assertRaises(ValueError):
            preview._decode(json.dumps(wire).encode(), limit - 1)
        for field in ("cutters", "infill", "brush"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                preview._decode(json.dumps({k: v for k, v in wire.items() if k != field}).encode(), limit)
        with self.assertRaises(ValueError):
            preview._decode(json.dumps(dict(wire, brush=dict(wire["brush"], auto_supports=True))).encode(), limit)

    def test_seam_cutter_scope_requires_exact_models_and_no_other_effects(self):
        wire = {key: value for key, value in WIRE.items() if key != "model"}
        pair = base64.b64encode(b"sample").decode()
        wire.update(scope=preview.SEAM_CUTTER_PLACED_SCOPE, models=[WIRE["model"]],
                    cutters=[WIRE["model"]], brush={"uv": pair, "png": pair})
        limit = 2 * len(STL) + 12
        selection, _, models = preview._decode(json.dumps(wire).encode(), limit)
        self.assertEqual((models, selection["_cutters"], selection["_brush"]),
                         ((STL,), (STL,), (b"sample", b"sample", False)))
        with self.assertRaises(ValueError):
            preview._decode(json.dumps(wire).encode(), limit - 1)
        for bad in ({"infill": {"model": WIRE["model"], "density": 50}},
                    {"tools": [0]}, {"models": [WIRE["model"]] * 2},
                    {"brush": dict(wire["brush"], auto_supports=True)},
                    {"scope": preview.BRUSH_PLACED_SCOPE}, {"scope": preview.CUTTER_PLACED_SCOPE}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                preview._decode(json.dumps(dict(wire, **bad)).encode(), 3 * len(STL))

    def test_mixed_volumes_keep_cutter_and_infill_distinct_with_one_budget(self):
        import base64
        wire = {key: value for key, value in WIRE.items() if key != "model"}
        cutter = STL + b"C"
        infill = STL + b"I"
        wire.update(scope=preview.MIXED_VOLUME_PLACED_SCOPE, models=[WIRE["model"]],
                    cutters=[base64.b64encode(cutter).decode()],
                    infill={"model": base64.b64encode(infill).decode(), "density": 80})
        size = len(STL) + len(cutter) + len(infill)
        selection, _, models = preview._decode(json.dumps(wire).encode(), size)
        self.assertEqual(models, (STL,))
        self.assertEqual(selection["_cutters"], (cutter,))
        self.assertEqual(selection["_infill"], (infill, 80))
        for change in ({"scope": preview.CUTTER_PLACED_SCOPE}, {"cutters": []}, {"models": [WIRE["model"]] * 2}):
            with self.assertRaises(ValueError):
                preview._decode(json.dumps(dict(wire, **change)).encode(), size)
        with self.assertRaises(ValueError):
            preview._decode(json.dumps(wire).encode(), size - 1)

    def test_brush_preview_keeps_sidecars_inside_the_shared_input_budget(self):
        wire = {key: value for key, value in WIRE.items() if key != "model"}
        wire.update(scope=preview.BRUSH_PLACED_SCOPE, models=[WIRE["model"]],
                    brush={"uv": "YQ==", "png": "Yg==", "auto_supports": True})
        selection, _, models = preview._decode(json.dumps(wire).encode(), len(STL) + 2)
        self.assertEqual((models, selection["_brush"]), ((STL,), (b"a", b"b", True)))
        for change in (dict(models=[WIRE["model"]]*2), dict(scope=preview.PLACED_SCOPE),
                       dict(brush=dict(wire["brush"], auto_supports=1)),
                       dict(brush=dict(wire["brush"], uv="/tmp/not-a-file.uv")),
                       dict(brush=dict(wire["brush"], path="input.uv"))):
            with self.subTest(change=change), self.assertRaises(ValueError):
                preview._decode(json.dumps(dict(wire, **change)).encode(), len(STL) + 2)
        with self.assertRaises(ValueError):
            preview._decode(json.dumps(wire).encode(), len(STL) + 1)

    def test_two_model_brushes_share_one_budget_and_preserve_wire_order(self):
        wire = {key: value for key, value in WIRE.items() if key != "model"}
        pairs = [{"uv": "YQ==", "png": "Yg=="}, {"uv": "Yw==", "png": "ZA=="}]
        wire.update(scope=preview.TWO_MODEL_BRUSH_SCOPE, models=[WIRE["model"]] * 2,
                    model_brushes=pairs, auto_supports=False)
        maximum = 2 * len(STL) + 4
        selection, _, models = preview._decode(json.dumps(wire).encode(), maximum)
        self.assertEqual(models, (STL, STL))
        self.assertEqual(selection["_two_brushes"], (((b"a", b"b"), (b"c", b"d")), False))
        for change in ({"model_brushes": pairs[:1]}, {"models": [WIRE["model"]]},
                       {"auto_supports": 0}, {"material_2": SELECTION["material"]},
                       {"prime_tower": {"x": 12, "y": 12}}, {"model_brushes": [pairs[0], {"uv": "YQ=="}]}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                preview._decode(json.dumps(dict(wire, **change)).encode(), maximum)
        with self.assertRaises(ValueError):
            preview._decode(json.dumps(wire).encode(), maximum - 1)

    def test_mixed_painted_plate_wire_keeps_plain_positions_and_limits(self):
        wire = {key: value for key, value in WIRE.items() if key != "model"}
        pair = {"uv": "YQ==", "png": "Yg=="}
        wire.update(scope=preview.MULTI_MODEL_BRUSH_SCOPE, models=[WIRE["model"]] * 3,
                    model_brushes=[None, pair, None], auto_supports=True)
        max_bytes = 3 * len(STL) + 2
        selection, _, meshes = preview._decode(json.dumps(wire).encode(), max_bytes)
        self.assertEqual(meshes, (STL, STL, STL))
        self.assertEqual(selection["_multi_brushes"], ((None, (b"a", b"b"), None), True))
        self.assertNotIn("_two_brushes", selection)
        for change in (
                {"model_brushes": [None] * 3}, {"model_brushes": [pair]},
                {"tools": [0, 0, 0]}, {"scope": preview.TWO_MODEL_BRUSH_SCOPE},
                {"models": [WIRE["model"]] * 13, "model_brushes": [pair] * 13}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                preview._decode(json.dumps(dict(wire, **change)).encode(), max_bytes * 10)
        with self.assertRaises(ValueError):
            preview._decode(json.dumps(wire).encode(), max_bytes - 1)

    def test_colour_brush_allows_verified_tower_shape_but_not_other_mix_fields(self):
        wire = {key: value for key, value in WIRE.items() if key != "model"}
        wire.update(scope=preview.COLOUR_PLACED_SCOPE, models=[WIRE["model"]],
                    material_2=SELECTION["material"], brush={"uv": "YQ==", "png": "Yg=="},
                    prime_tower={"x": 55, "y": 60})
        selection, _, _ = preview._decode(json.dumps(wire).encode(), len(STL) + 2)
        self.assertEqual(selection["prime_tower"], {"x": 55, "y": 60})
        self.assertEqual(selection["_brush"], (b"a", b"b", False))
        for change in ({"material_2": None}, {"prime_tower": {"x": -1, "y": 0}},
                       {"brush": dict(wire["brush"], auto_supports="no")}, {"tools": [0]}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                preview._decode(json.dumps(dict(wire, **change)).encode(), len(STL) + 2)

    def test_colour_scope_does_not_accept_infill_or_an_infill_scope_with_two_tools(self):
        wire = {key: value for key, value in WIRE.items() if key != "model"}
        wire.update(scope=preview.COLOUR_PLACED_SCOPE, models=[WIRE["model"]],
                    material_2=SELECTION["material"], brush={"uv": "YQ==", "png": "Yg=="},
                    infill={"model": WIRE["model"], "density": 0})
        for scope in (preview.COLOUR_PLACED_SCOPE, preview.INFILL_BRUSH_SCOPES["support"],
                      preview.INFILL_PLACED_SCOPE):
            with self.subTest(scope=scope), self.assertRaisesRegex(ValueError, "scope"):
                preview._decode(json.dumps(dict(wire, scope=scope)).encode(), 2 * len(STL) + 2)

    def test_colour_pair_wire_has_two_colour_atlases_and_optional_tower(self):
        wire = {key: value for key, value in WIRE.items() if key != "model"}
        pair = {"uv": "YQ==", "png": "Yg=="}
        wire.update(scope=preview.COLOUR_PAIR_PLACED_SCOPE, models=[WIRE["model"]] * 2,
                    material_2=SELECTION["material"], auto_supports=False, model_brushes=[pair, pair])
        maximum = 2 * len(STL) + 4
        selection, _, models = preview._decode(json.dumps(wire).encode(), maximum)
        self.assertEqual(models, (STL, STL))
        self.assertEqual(selection["_colour_pair"], (((b"a", b"b"), (b"a", b"b")), False))
        tower = {"x": 55, "y": 60}
        selection, _, _ = preview._decode(json.dumps(wire | {"prime_tower": tower}).encode(), maximum)
        self.assertEqual(selection["prime_tower"], tower)
        selection, _, _ = preview._decode(json.dumps(wire | {"auto_supports": True, "prime_tower": tower}).encode(), maximum)
        self.assertTrue(selection["_colour_pair"][1])  # Runner verifies both atlas channels.
        selection, _, _ = preview._decode(json.dumps(wire | {"model_brushes": [None, pair]}).encode(), maximum)
        self.assertEqual(selection["_colour_pair"], ((None, (b"a", b"b")), False))
        for count in (3, 12):
            enlarged = wire | {"models": [WIRE["model"]] * count, "model_brushes": [pair] * count,
                               "auto_supports": True, "prime_tower": tower}
            selection, _, models = preview._decode(json.dumps(enlarged).encode(), count * (len(STL) + 2))
            self.assertEqual(len(models), count)
            self.assertEqual(len(selection["_colour_pair"][0]), count)
            self.assertTrue(selection["_colour_pair"][1])
        with self.assertRaises(ValueError):
            preview._decode(json.dumps(wire | {
                "models": [WIRE["model"]] * 13, "model_brushes": [pair] * 13,
            }).encode(), 13 * (len(STL) + 2))
        for change in (
                {"material_2": "materials/another.xml.fdm_material"}, {"auto_supports": "yes"},
                {"model_brushes": [None, None]}, {"model_brushes": [pair]},
                {"tools": [0, 1]}, {"prime_tower": {"x": -1, "y": 60}}, {"cutters": []}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                preview._decode(json.dumps(wire | change).encode(), maximum)

    def test_colour_support_wire_requires_same_material_and_checks_tower(self):
        wire = {key: value for key, value in WIRE.items() if key != "model"}
        wire.update(scope=preview.COLOUR_PLACED_SCOPE, models=[WIRE["model"]],
                    material_2=SELECTION["material"], brush={"uv": "YQ==", "png": "Yg==", "auto_supports": True})
        tower = {"x": 55, "y": 60}
        selection, _, _ = preview._decode(json.dumps(wire | {"prime_tower": tower}).encode(), len(STL) + 2)
        self.assertEqual(selection["_brush"], (b"a", b"b", True))
        self.assertEqual(selection["prime_tower"], tower)
        for change in ({"material_2": "materials/other.xml.fdm_material"}, {"prime_tower": {"x": -1, "y": 60}}):
            with self.assertRaises(ValueError):
                preview._decode(json.dumps(dict(wire, **change)).encode(), len(STL) + 2)

    def test_tower_is_admitted_only_for_valid_prepared_dual_envelope(self):
        wire = {key: value for key, value in WIRE.items() if key != "model"}
        wire.update(scope=preview.DUAL_PLACED_SCOPE, models=[WIRE["model"]] * 2, tools=[0, 1],
                    material_2="materials/second.xml.fdm_material", prime_tower={"x": 100.1234, "y": 90})
        selection = preview._decode(json.dumps(wire).encode(), 2 * len(STL))[0]
        self.assertEqual(selection["prime_tower"], {"x": 100.123, "y": 90.0})
        with self.assertRaisesRegex(ValueError, "both"):
            preview._decode(json.dumps(dict(wire, tools=[1, 1])).encode(), 2 * len(STL))
        for bad in ({"x": True, "y": 50}, {"x": -1, "y": 50}, {"x": 1001, "y": 50},
                    {"x": 20, "y": float("inf")}, {"x": 20}, None):
            wire["prime_tower"] = bad
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                preview._decode(json.dumps(wire).encode(), 2 * len(STL))
        with self.assertRaises(ValueError):
            preview._decode(json.dumps(dict(WIRE, prime_tower={"x": 20, "y": 50})).encode(), len(STL))
