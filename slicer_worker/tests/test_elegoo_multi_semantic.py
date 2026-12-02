"""Exact independent Elegoo semantic 3MF and authenticated worker contract."""
import base64
import json
import uuid
from unittest import TestCase
from unittest.mock import patch

from scripts.probe_elegoo_spatial_paint import source
from core.slicer_plate_3mf import build_plate_3mf
from slicer_worker.elegoo_multi_semantic_validation import validate_elegoo_multi_semantic_3mf
from slicer_worker.runner import WorkerError
from slicer_worker.service import _decode_payload


def fixture(kinds):
    rows = [source(kind, index, (-42, 42)[index], {})[0]
            for index, kind in enumerate(kinds)]
    return build_plate_3mf(rows, bed_width=220, bed_depth=220,
                           preserve_native_object_placement=True)


def request(raw, *, support=False):
    enc = lambda data: base64.b64encode(data).decode()
    filament = enc(b'{"filament_diameter":["1.75"]}')
    process = b'{"enable_support":"1","support_type":"normal(manual)"}' if support else b'{}'
    return {
        "job_id": str(uuid.uuid4()), "engine": "elegooslicer",
        "engine_version": "1.5.3.5", "model_format": "3mf",
        "model": enc(raw), "printer_profile": enc(b'{"support_mms":"1"}'),
        "filament_profile": filament, "process_profile": enc(process),
        "elegoo_multi_semantic_project": True,
    }


class ElegooIndependentPaintContractTests(TestCase):
    def test_exact_three_paired_source_combinations_are_admitted(self):
        for kinds in (("seam", "seam"), ("fuzzy", "fuzzy"),
                      ("support", "seam"), ("seam", "support")):
            with self.subTest(kinds=kinds):
                archive = fixture(kinds)
                qualified = validate_elegoo_multi_semantic_3mf(archive)
                self.assertEqual(len(qualified), 2)
                with patch("slicer_worker.service.validate_worker_3mf") as validator:
                    decoded = _decode_payload(request(
                        archive, support="support" in kinds))
                self.assertTrue(decoded["elegoo_multi_semantic_project"])
                validator.assert_called_once_with(
                    archive, native_tool_count=None, snapmaker_single_material=True)

    def test_single_source_and_unqualified_pair_do_not_enable_contract(self):
        for kinds in (("support", "support"), ("fuzzy", "seam")):
            with self.subTest(kinds=kinds), self.assertRaises(WorkerError):
                validate_elegoo_multi_semantic_3mf(fixture(kinds))
        one = source("seam", 0, -42, {})[0]
        archive = build_plate_3mf([one], bed_width=220, bed_depth=220,
                                  preserve_native_object_placement=True)
        with self.assertRaises(WorkerError):
            validate_elegoo_multi_semantic_3mf(archive)

    def test_signed_worker_rejects_wrong_version_forged_flags_and_palette(self):
        correct = request(fixture(("seam", "seam")))
        for changes in ({"engine_version": "1.5.3.4"},
                        {"engine": "orcaslicer"},
                        {"elegoo_multi_semantic_project": False},
                        {"elegoo_multi_semantic_project": 1},
                        {"filament_profiles": [correct["filament_profile"]] * 2},
                        {"native_modifier_project": True},
                        {"elegoo_multi_support_project": True}):
            with self.subTest(changes=changes), self.assertRaises(WorkerError):
                _decode_payload({**correct, **changes})

    def test_support_requires_native_manual_mode(self):
        original = request(fixture(("support", "seam")), support=True)
        for process in (b'{}', b'{"enable_support":"0","support_type":"normal(manual)"}',
                        b'{"enable_support":"1","support_type":"normal(auto)"}'):
            with self.subTest(process=process), self.assertRaises(WorkerError):
                _decode_payload({**original, "process_profile":
                    base64.b64encode(process).decode()})
