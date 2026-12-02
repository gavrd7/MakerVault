"""Server-side worker contract for qualified CC2 two/four-colour support."""
import base64
import uuid
from unittest import TestCase
from unittest.mock import patch

from slicer_worker.runner import WorkerError
from slicer_worker.service import _decode_payload


def payload():
    filament = base64.b64encode(b'{"filament_diameter":["1.75"]}').decode()
    return {
        "job_id": str(uuid.uuid4()),
        "engine": "elegooslicer",
        "engine_version": "1.5.3.5",
        "model_format": "3mf",
        "model": base64.b64encode(b"3mf fixture validated separately").decode(),
        "printer_profile": base64.b64encode(b'{"support_mms":"1"}').decode(),
        "process_profile": base64.b64encode(b'{"support_type":"normal(manual)"}').decode(),
        "filament_profile": filament,
        "filament_profiles": [filament, filament],
        "elegoo_colour_support_project": True,
    }


class ElegooCombinedColourSupportWorkerTests(TestCase):
    def test_explicit_two_tool_contract_runs_strict_common_3mf_validator(self):
        with patch("slicer_worker.service.validate_worker_3mf") as validate:
            result = _decode_payload(payload())
        self.assertTrue(result["elegoo_colour_support_project"])
        validate.assert_called_once_with(
            result["model"], native_tool_count=2,
            allow_elegoo_research_colour_support=True)

    def test_explicit_four_tool_contract_runs_strict_common_3mf_validator(self):
        original = payload()
        original["filament_profiles"] = original["filament_profiles"] * 2
        with patch("slicer_worker.service.validate_worker_3mf") as validate:
            result = _decode_payload(original)
        self.assertTrue(result["elegoo_colour_support_project"])
        validate.assert_called_once_with(
            result["model"], native_tool_count=4,
            allow_elegoo_research_colour_support=True)

    def test_other_versions_flags_and_palettes_cannot_activate_native_combination(self):
        original = payload()
        for change in (
            {"engine": "orcaslicer"},
            {"engine_version": "1.5.3.4"},
            {"model_format": "stl"},
            {"filament_profiles": original["filament_profiles"] * 3},
            {"filament_profiles": original["filament_profiles"] + [original["filament_profile"]]},
            {"elegoo_colour_support_project": False},
            {"elegoo_colour_support_project": 1},
            {"native_modifier_project": True},
            {"snapmaker_painted_project": True},
            {"creality_native_project": True},
        ):
            with self.subTest(change=change), self.assertRaises(WorkerError):
                _decode_payload({**original, **change})

    def test_no_opt_in_uses_default_3mf_semantic_rejection(self):
        original = payload()
        original.pop("elegoo_colour_support_project")
        with patch("slicer_worker.service.validate_worker_3mf") as validate:
            result = _decode_payload(original)
        self.assertNotIn("elegoo_colour_support_project", result)
        validate.assert_called_once_with(result["model"], native_tool_count=2)


class ElegooCanvasSemanticWorkerTests(TestCase):
    def test_qualified_channels_use_strict_validator(self):
        for mode, attribute in (("seam", "paint_seam"), ("fuzzy", "paint_fuzzy_skin")):
            request = payload()
            request.pop("elegoo_colour_support_project")
            request["elegoo_colour_semantic_project"] = mode
            with patch("slicer_worker.service.validate_worker_3mf") as validate:
                result = _decode_payload(request)
            validate.assert_called_once_with(result["model"], native_tool_count=2,
                                             elegoo_research_colour_semantic=attribute)
            for mutation in ({"engine": "orcaslicer"}, {"engine_version": "1.5.3.4"},
                             {"elegoo_colour_semantic_project": "support"},
                             {"elegoo_colour_support_project": True}):
                with self.assertRaises(WorkerError):
                    _decode_payload({**request, **mutation})


class ElegooSeamModifierSignedWorkerTests(TestCase):
    def test_approved_native_modifier_flag_enables_both_strict_validators(self):
        request = payload()
        request.pop("filament_profiles")
        request.pop("elegoo_colour_support_project")
        request["native_modifier_project"] = True
        request["elegoo_seam_modifier_project"] = True
        with patch("slicer_worker.service.validate_worker_3mf") as validate, patch(
                "slicer_worker.modifier_3mf_validation.validate_elegoo_seam_modifier_3mf"
                ) as exact:
            decoded = _decode_payload(request)
        self.assertTrue(decoded["elegoo_seam_modifier_project"])
        validate.assert_called_once_with(decoded["model"], allow_native_modifier_fixture=True,
                                         snapmaker_single_material=True)
        exact.assert_called_once_with(decoded["model"])
        for mutation in (
            {"engine": "orcaslicer"},
            {"engine_version": "1.5.3.4"},
            {"native_modifier_project": False},
            {"elegoo_seam_modifier_project": False},
            {"elegoo_colour_support_project": True},
            {"filament_profiles": [request["filament_profile"]] * 2},
        ):
            with self.subTest(mutation=mutation), self.assertRaises(WorkerError):
                _decode_payload({**request, **mutation})


class ElegooColourVariableLayerWorkerTests(TestCase):
    def test_two_or_four_colour_native_palette_may_enable_original_layer_ranges(self):
        request = payload()
        request.pop("elegoo_colour_support_project")
        request["elegoo_colour_layer_project"] = True
        with patch("slicer_worker.service.validate_worker_3mf") as validate:
            decoded = _decode_payload(request)
        self.assertTrue(decoded["elegoo_colour_layer_project"])
        validate.assert_called_once_with(
            decoded["model"], native_tool_count=2,
            allow_elegoo_colour_layer_ranges=True)
        four = {**request, "filament_profiles": request["filament_profiles"] * 2,
                "process_profile": base64.b64encode(b'{"enable_prime_tower":"0"}').decode()}
        with patch("slicer_worker.service.validate_worker_3mf") as validate:
            decoded = _decode_payload(four)
        validate.assert_called_once_with(decoded["model"], native_tool_count=4,
                                         allow_elegoo_colour_layer_ranges=True)
        for change in (
            {"engine": "orcaslicer"},
            {"engine_version": "1.5.3.4"},
            {"elegoo_colour_layer_project": False},
            {"elegoo_colour_layer_project": 1},
            {"filament_profiles": request["filament_profiles"] * 2},
            {"native_modifier_project": True},
            {"elegoo_colour_support_project": True},
            {"elegoo_colour_semantic_project": "seam"},
        ):
            with self.subTest(change=change), self.assertRaises(WorkerError):
                _decode_payload({**request, **change})


class ElegooSeamNegativeSignedWorkerTests(TestCase):
    def test_negative_project_requires_own_signed_worker_and_exact_validator(self):
        request = payload()
        request.pop("filament_profiles")
        request.pop("elegoo_colour_support_project")
        request["native_modifier_project"] = True
        request["elegoo_seam_negative_project"] = True
        with patch("slicer_worker.service.validate_worker_3mf") as validate, patch(
                "slicer_worker.modifier_3mf_validation.validate_elegoo_seam_negative_3mf"
                ) as exact:
            decoded = _decode_payload(request)
        self.assertTrue(decoded["elegoo_seam_negative_project"])
        validate.assert_called_once_with(
            decoded["model"], allow_native_modifier_fixture=True,
            snapmaker_single_material=True)
        exact.assert_called_once_with(decoded["model"])
        for change in (
            {"engine": "orcaslicer"},
            {"engine_version": "1.5.3.4"},
            {"elegoo_seam_negative_project": False},
            {"native_modifier_project": False},
            {"elegoo_seam_modifier_project": True},
            {"elegoo_colour_layer_project": True},
            {"filament_profiles": [request["filament_profile"]] * 2},
        ):
            with self.subTest(change=change), self.assertRaises(WorkerError):
                _decode_payload({**request, **change})
