"""Anycubic native worker protocol is strict until advanced fixtures pass."""
import base64
from unittest import TestCase
import uuid

from slicer_worker.service import _decode_payload
from slicer_worker.runner import WorkerError


class AnycubicWorkerContractTests(TestCase):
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
        self.assertEqual(decoded["engine"], "anycubicslicernext")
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
