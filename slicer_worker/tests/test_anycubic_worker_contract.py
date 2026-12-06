"""Anycubic native worker protocol is strict until advanced fixtures pass."""
import base64
from unittest import TestCase
from unittest.mock import patch
import uuid

from slicer_worker.service import _decode_payload
from slicer_worker.runner import WorkerError


class AnycubicWorkerContractTests(TestCase):
    def setUp(self):
        # These are protocol fixtures, not real installed-runtime approvals.
        # Each test exercises request structure with a separately mocked
        # reviewed source. Production never accepts a version-only bypass.
        for name in ("_anycubic_native_3mf_qualified",
                     "slicer_worker.engine_compatibility_qualification.installed_native_features_pass"):
            target = ("slicer_worker.service." + name if not "." in name else name)
            checked = patch(target, return_value=True)
            checked.start()
            self.addCleanup(checked.stop)

    @staticmethod
    def fixture():
        return {
            "job_id": str(uuid.uuid4()), "engine": "anycubicslicernext",
            "engine_version": "2.0.0.7",
            "model": base64.b64encode(b"fixture").decode(),
            "printer_profile": base64.b64encode(b'{"type":"machine"}').decode(),
            "filament_profile": base64.b64encode(b'{"type":"filament"}').decode(),
            "process_profile": base64.b64encode(b'{"type":"process"}').decode(),
        }

    def test_single_material_native_stl_is_admitted_to_shared_runner(self):
        decoded = _decode_payload(self.fixture())
        self.assertEqual(decoded["model"], b"fixture")
        self.assertEqual(decoded["model_format"], "stl")

    def test_rejects_unknown_version_and_unverified_combinations(self):
        fixture = self.fixture()
        for mutation in (
            {"engine_version": "2.0.0"},
            {"engine_version": "../../runtime"},
            {"model_format": "3mf"},
            {"filament_profiles": [fixture["filament_profile"]] * 2},
            {"native_modifier_project": True},
            {"snapmaker_painted_project": True},
            {"elegoo_colour_layer_project": True},
        ):
            with self.subTest(mutation=mutation), self.assertRaises(WorkerError):
                _decode_payload({**fixture, **mutation})

    def test_explicit_native_3mf_contract_admits_common_multitool_not_vendor_archive(self):
        from slicer_worker.tests.test_anycubic_native_project import fixture as project_fixture
        sample = self.fixture()
        sample["model_format"] = "3mf"
        sample["model"] = base64.b64encode(project_fixture()).decode()
        sample["filament_profiles"] = [sample["filament_profile"],
                                       base64.b64encode(b'{"type":"filament","name":"T1"}').decode()]
        sample["anycubic_native_project"] = True
        decoded = _decode_payload(sample)
        self.assertTrue(decoded["anycubic_native_project"])
        self.assertEqual(len(decoded["filament_profiles"]), 2)
        with self.assertRaisesRegex(WorkerError,"reviewed Kobra X profile|two to sixteen"):
            _decode_payload({**sample,"filament_profiles":
                             [sample["filament_profile"]]*5})
        with patch("slicer_worker.service._anycubic_native_3mf_qualified",
                   return_value=False), self.assertRaises(WorkerError):
            _decode_payload({**sample,"engine_version":"2.0.0.8"})
        with self.assertRaises(WorkerError):
            _decode_payload({**sample,"anycubic_native_project":False})
        with self.assertRaises(WorkerError):
            _decode_payload({**sample,"snapmaker_painted_project":True})

    def test_reviewed_new_version_uses_exact_worker_feature_gate(self):
        from slicer_worker.tests.test_anycubic_native_project import fixture as native_fixture
        sample = self.fixture()
        sample.update({
            "engine_version": "2.0.0.8",
            "model_format": "3mf", "anycubic_native_project": True,
            "model": base64.b64encode(native_fixture()).decode(),
            "filament_profiles": [sample["filament_profile"],
                base64.b64encode(b'{"type":"filament","name":"T1"}').decode()],
        })
        with patch("slicer_worker.service._anycubic_native_3mf_qualified",
                   return_value=False):
            with self.assertRaisesRegex(WorkerError, "Unverified Anycubic"):
                _decode_payload(sample)
        with (patch("slicer_worker.service._anycubic_native_3mf_qualified",
                    return_value=True),
              patch("slicer_worker.engine_compatibility_qualification.installed_native_features_pass",
                    return_value=True) as reviewed):
            decoded = _decode_payload(sample)
            self.assertEqual(reviewed.call_args.args[-1],
                             frozenset({"single_material_gcode", "multi_material_gcode"}))
        self.assertTrue(decoded["anycubic_native_project"])
        self.assertEqual(len(decoded["filament_profiles"]), 2)
        # Review of a native project is not permission for untested five-
        # material palette admission, even when its source can represent more.
        with patch("slicer_worker.service._anycubic_native_3mf_qualified",
                   return_value=True):
            with self.assertRaisesRegex(WorkerError, "reviewed Kobra X profile|two to sixteen"):
                _decode_payload({**sample, "filament_profiles":
                    [sample["filament_profile"]] * 5})

    def test_future_native_3mf_worker_rejects_unreviewed_source_paint(self):
        from slicer_worker.tests.test_anycubic_native_project import fixture as native_fixture
        from slicer_worker.tests.test_anycubic_native_feature_admission import project
        sample = self.fixture()
        sample.update({
            "engine_version": "2.0.0.8",
            "model_format": "3mf", "anycubic_native_project": True,
            "filament_profiles": [sample["filament_profile"],
                base64.b64encode(b'{"type":"filament","name":"T1"}').decode()],
        })
        from slicer_worker.engine_compatibility_qualification import (
            ANYCUBIC_REVIEWED_NATIVE_3MF,
        )
        self.assertEqual(ANYCUBIC_REVIEWED_NATIVE_3MF,
                         frozenset({"single_material_gcode", "multi_material_gcode"}))
        sample["model"] = base64.b64encode(native_fixture()).decode()
        with (patch("slicer_worker.service._anycubic_native_3mf_qualified",
                    return_value=True),
              patch("slicer_worker.engine_compatibility_qualification.installed_native_features_pass",
                    return_value=False) as approve):
            with self.assertRaisesRegex(WorkerError, "reviewed native evidence"):
                _decode_payload(sample)
            self.assertEqual(approve.call_args.args[-1],
                             frozenset({"single_material_gcode", "multi_material_gcode"}))
        sample["model"] = base64.b64encode(project(
            facets=("paint_color", "paint_seam"))).decode()
        sample["process_profile"] = base64.b64encode(
            b'{"type":"process","seam_position":"random"}').decode()
        with (patch("slicer_worker.service._anycubic_native_3mf_qualified",
                    return_value=True),
              patch("slicer_worker.engine_compatibility_qualification.installed_native_features_pass",
                    return_value=False) as approve):
            with self.assertRaises(WorkerError):
                _decode_payload(sample)
            self.assertIn("colour_painting", approve.call_args.args[-1])
            self.assertIn("seam_painting", approve.call_args.args[-1])
            self.assertIn("combined_features", approve.call_args.args[-1])

    def test_native_modifier_and_seam_keep_separate_single_material_contract(self):
        from slicer_worker.tests.test_modifier_3mf_validation import fixture as region_fixture
        from slicer_worker.tests.test_modifier_3mf_validation import ElegooPaintedPositiveModifierContractTests
        sample=self.fixture()
        sample.update({"model_format":"3mf","anycubic_native_project":True,
                       "native_modifier_project":True})
        sample["model"] = base64.b64encode(region_fixture()).decode()
        self.assertTrue(_decode_payload(sample)["native_modifier_project"])
        sample["anycubic_region_seam_project"] = True
        with self.assertRaises(WorkerError):
            _decode_payload(sample)
        sample["model"] = base64.b64encode(
            ElegooPaintedPositiveModifierContractTests.seam_project()).decode()
        # A painted seam is not a qualified native effect unless the actual
        # CLI process is configured with the same random seam preference.
        with self.assertRaisesRegex(WorkerError, "seam painting"):
            _decode_payload(sample)
        sample["process_profile"] = base64.b64encode(
            b'{"type":"process","seam_position":"random"}').decode()
        self.assertTrue(_decode_payload(sample)["anycubic_region_seam_project"])
        with self.assertRaises(WorkerError):
            _decode_payload({**sample,"filament_profiles":[sample["filament_profile"]]*2})

    def test_painted_positive_modifier_research_is_explicitly_scoped(self):
        from slicer_worker.tests.test_anycubic_painted_modifier_validator import painted_modifier
        sample = self.fixture()
        sample.update({
            "model_format": "3mf",
            "anycubic_native_project": True,
            "native_modifier_project": True,
            "anycubic_painted_modifier_research": True,
            "filament_profiles": [
                sample["filament_profile"],
                base64.b64encode(b'{"type":"filament","name":"Paint T1"}').decode(),
            ],
            "model": base64.b64encode(painted_modifier()).decode(),
        })
        decoded = _decode_payload(sample)
        self.assertTrue(decoded["anycubic_painted_modifier_research"])
        self.assertTrue(decoded["native_modifier_project"])
        self.assertEqual(len(decoded["filament_profiles"]), 2)
        # This is not the ordinary multi-material/modifier transport.
        with self.assertRaises(WorkerError):
            _decode_payload({k: v for k, v in sample.items()
                             if k != "anycubic_painted_modifier_research"})
        for changes in (
            {"engine_version": "2.0.0.8"},
            {"anycubic_painted_modifier_research": False},
            {"native_modifier_project": False},
            {"anycubic_region_seam_project": True},
            {"filament_profiles": sample["filament_profiles"][:1]},
            {"filament_profiles": sample["filament_profiles"] * 2},
        ):
            with self.subTest(changes=changes), self.assertRaises(WorkerError):
                _decode_payload({**sample, **changes})
        with self.assertRaises(WorkerError):
            _decode_payload({**sample,
                "model": base64.b64encode(painted_modifier(negative=True)).decode()})
        with self.assertRaises(WorkerError):
            _decode_payload({**sample,
                "model": base64.b64encode(painted_modifier(wall_only=True)).decode()})
        with self.assertRaises(WorkerError):
            _decode_payload({**sample, "engine": "orcaslicer",
                             "engine_version": "2.5.0"})

    def test_qualified_painted_negative_and_infill_worker_contracts(self):
        from slicer_worker.tests.test_anycubic_painted_modifier_validator import painted_modifier
        sample = self.fixture()
        sample.update({
            "model_format": "3mf", "anycubic_native_project": True,
            "native_modifier_project": True,
            "anycubic_painted_region_project": True,
            "filament_profiles": [
                sample["filament_profile"],
                base64.b64encode(
                    b'{"type":"filament","name":"Second native material"}').decode(),
            ],
        })
        for negative in (False, True):
            source = painted_modifier(negative=negative)
            request = {**sample, "model": base64.b64encode(source).decode()}
            with self.subTest(negative=negative):
                files = _decode_payload(request)
                self.assertTrue(files["anycubic_painted_region_project"])
                self.assertEqual(files["anycubic_painted_negative_project"], negative)
                self.assertEqual(len(files["filament_profiles"]), 2)
                # No implicit privilege from 3MF contents or a normal
                # colour request; an explicit server-issued route is required.
                with self.assertRaises(WorkerError):
                    _decode_payload({k: v for k, v in request.items()
                                     if k != "anycubic_painted_region_project"})
        for changes in (
            {"engine_version": "2.0.0.8"},
            {"anycubic_painted_region_project": False},
            {"anycubic_region_seam_project": True},
            {"anycubic_painted_modifier_research": True},
            {"native_modifier_project": False},
            {"filament_profiles": sample["filament_profiles"][:1]},
            {"filament_profiles": sample["filament_profiles"] * 2},
        ):
            with self.subTest(changes=changes), self.assertRaises(WorkerError):
                _decode_payload({**sample, "model": base64.b64encode(
                    painted_modifier(negative=True)).decode(), **changes})


    def test_expanded_palette_requires_exact_review_and_plain_source(self):
        import json
        import runpy
        import sys
        from pathlib import Path
        script = Path(__file__).resolve().parents[2] / "scripts"
        with patch.object(sys, "path", [str(script), *sys.path]):
            build = runpy.run_path(str(script / "probe_anycubic_kobra_x_3mf.py"))["project_expanded_virtual_tools"]
        sample = self.fixture()
        sample.update(model_format="3mf", anycubic_native_project=True,
                      model=base64.b64encode(build(5)).decode(),
                      filament_profiles=[sample["filament_profile"]] * 5,
                      printer_profile=base64.b64encode(json.dumps({
                          "printer_model": "Anycubic Kobra X", "nozzle_diameter": ["0.4"],
                          "single_extruder_multi_material": "1"}).encode()).decode())
        with patch("slicer_worker.service._anycubic_expanded_qualified", return_value=False):
            with self.assertRaises(WorkerError):
                _decode_payload(sample)
        with patch("slicer_worker.service._anycubic_expanded_qualified", return_value=True):
            self.assertEqual(len(_decode_payload(sample)["filament_profiles"]), 5)
            bad = {**sample, "process_profile": base64.b64encode(
                json.dumps({"flush_volumes_matrix": ["1"] * 25}).encode()).decode()}
            with self.assertRaisesRegex(WorkerError, "custom flushing"):
                _decode_payload(bad)
        full = {**sample, "model": base64.b64encode(build(16)).decode(),
                "filament_profiles": [sample["filament_profile"]] * 16}
        with patch("slicer_worker.service._anycubic_expanded_qualified",
                   side_effect=lambda version, *, full=False: not full):
            with self.assertRaises(WorkerError):
                _decode_payload(full)
        with patch("slicer_worker.service._anycubic_expanded_qualified", return_value=True) as gate:
            self.assertEqual(len(_decode_payload(full)["filament_profiles"]), 16)
            gate.assert_called_with("2.0.0.7", full=True)


    def test_two_model_support_requires_its_own_exact_binary_receipt(self):
        import json
        import runpy
        import sys
        from pathlib import Path
        script = Path(__file__).resolve().parents[2] / "scripts"
        with patch.object(sys, "path", [str(script), *sys.path]):
            build = runpy.run_path(str(script / "probe_anycubic_kobra_x_3mf.py"))[
                "two_painted_support_models_project"]
        sample = self.fixture()
        sample.update(model_format="3mf", anycubic_native_project=True,
                      model=base64.b64encode(build(enforcer=True, second_enforcer=False)).decode(),
                      filament_profiles=[sample["filament_profile"]] * 4,
                      process_profile=base64.b64encode(json.dumps({
                          "enable_support": "1", "support_type": "normal(manual)",
                          "support_on_build_plate_only": "0"}).encode()).decode())
        with patch("slicer_worker.engine_compatibility_qualification.installed_native_features_pass",
                   return_value=False):
            with self.assertRaisesRegex(WorkerError, "independent Anycubic support|Independent Anycubic support"):
                _decode_payload(sample)
        with patch("slicer_worker.engine_compatibility_qualification.installed_native_features_pass",
                   return_value=True) as review:
            self.assertTrue(_decode_payload(sample)["anycubic_native_project"])
            self.assertIn("independent_support_models", review.call_args.args[-1])
        # A future exact-binary receipt for the specific combination must
        # not require unrelated combined negative/paint qualification.
        def approved(store, configured, engine, version, required):
            return "combined_features" not in required
        with patch("slicer_worker.engine_compatibility_qualification.installed_native_features_pass",
                   side_effect=approved) as review:
            self.assertTrue(_decode_payload({**sample, "engine_version": "2.0.0.8"})["anycubic_native_project"])
            self.assertIn("independent_support_models", review.call_args.args[-1])
            self.assertNotIn("combined_features", review.call_args.args[-1])

    def test_tower_purge_requires_independent_receipt_and_derives_private_profiles(self):
        import json
        from slicer_worker.tests.test_anycubic_tower_flush import project_four_tools
        encode = lambda value: base64.b64encode(json.dumps(value).encode()).decode()
        sample = self.fixture()
        sample.update(model_format="3mf", anycubic_native_project=True,
            model=base64.b64encode(project_four_tools(2)).decode(),
            printer_profile=encode({"type":"machine", "printer_model":"Anycubic Kobra X",
                                    "nozzle_diameter":["0.4"], "single_extruder_multi_material":"1"}),
            process_profile=encode({"type":"process", "prime_tower_width":"60"}),
            filament_profile=encode({"type":"filament", "filament_diameter":["1.75"]}),
            anycubic_tower_flush={"forward":80,"reverse":260,"multiplier":1})
        sample["filament_profiles"] = [sample["filament_profile"]] * 2
        with patch("slicer_worker.engine_compatibility_qualification.installed_native_features_pass",
                   return_value=False), self.assertRaisesRegex(WorkerError, "exact official binary"):
            _decode_payload(sample)
        with patch("slicer_worker.engine_compatibility_qualification.installed_native_features_pass",
                   return_value=True) as reviewed:
            decoded = _decode_payload(sample)
            self.assertTrue(any("tower_flush_volume_effect" in call.args[-1]
                                for call in reviewed.call_args_list))
            self.assertEqual(json.loads(decoded["printer_profile"])["purge_in_prime_tower"], "1")
            self.assertEqual(json.loads(decoded["process_profile"])["flush_volumes_matrix"],
                             ["0","80","260","0"])
            with self.assertRaises(WorkerError):
                _decode_payload({**sample, "anycubic_tower_flush": {"forward":40,"reverse":260,"multiplier":1}})
            with self.assertRaises(WorkerError):
                _decode_payload({**sample, "engine": "orcaslicer"})
