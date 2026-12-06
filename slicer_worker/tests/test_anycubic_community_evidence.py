"""Community review envelope must be tied to the exact staged launcher."""
import hashlib
import struct
import unittest

from scripts.assemble_anycubic_community_evidence import assemble_community_evidence
from slicer_worker.anycubic_community_inspection import native_manifest_sha256
from slicer_worker.anycubic_feature_suite_report import feature_report, SUITES
from slicer_worker.anycubic_native_effects import effect_report
from slicer_worker.anycubic_offline_readiness import (
    extended_report, CAPACITY_LEGS, TOWER_FLUSH_RESEARCH_KEYS,
)
import json


class CommunityEvidenceTests(unittest.TestCase):
    def setUp(self):
        version = "2.0.0.7"
        sha = "a"*64
        self.arch = "df56cbca6ff6a2b7c148b03e717e345ec2744285e4b841d7afc83ce8344ab5bf"
        files = {"AppRun": {"sha256": sha},
                 "bin/AnycubicSlicerNext": {"sha256": "b"*64},
                 "resources/build-version.txt": {"sha256": "c"*64}}
        self.candidate = {
            "publisher_signature_verified": False, "runtime_approved": False,
            "application_version": version, "archive_sha256": self.arch,
            "launcher_sha256": sha, "native_elf_sha256": "b"*64,
            "staged_files": files, "payload_manifest_sha256": native_manifest_sha256(files),
        }
        self.feature = json.dumps(feature_report(version, **{
            name: name == "multi_material_gcode" for name in SUITES})).encode()
        self.effect = json.dumps(effect_report(version, prime_tower_position=True,
                                               flush_volume_effect=False)).encode()
        self.extended = json.dumps(extended_report(
            version, capacity={leg: False for leg in CAPACITY_LEGS},
            flush_multiplier=False, independent_support=True,
            tower_flush_research={key: False for key in TOWER_FLUSH_RESEARCH_KEYS})).encode()

    def assemble(self, **overrides):
        from unittest.mock import patch
        with patch.dict("slicer_worker.anycubic_community_policy.REVIEWED_NATIVE_ELF",
                        {("MineTech13/anycubic-slicer-next", "2.0.0.7"): "b"*64}):
            return assemble_community_evidence(
                overrides.get("candidate", self.candidate),
                self.feature, self.effect, self.extended,
                provider="MineTech13/anycubic-slicer-next", archive_sha=self.arch,
                worker_passed=overrides.get("worker_passed", True))

    def test_source_specific_failure_receipts(self):
        report = self.assemble()
        self.assertEqual(report["qualification"]["features"]["single_material_gcode"], "passed")
        self.assertEqual(report["qualification"]["features"]["flush_volume_effect"], "failed")
        self.assertEqual(report["qualification"]["features"]["negative_volumes"], "failed")
        self.assertFalse(report["installation_approved"])
        self.assertNotIn("official_package_sha256", report)

    def test_modified_staged_files_or_unrun_worker_rejected(self):
        with self.assertRaises(ValueError):
            self.assemble(worker_passed=False)
        for changed in (
            {**self.candidate, "launcher_sha256": "c"*64},
            {**self.candidate, "payload_manifest_sha256": "c"*64},
            {**self.candidate, "archive_sha256": "f"*64},
            {**self.candidate, "publisher_signature_verified": True},
        ):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                self.assemble(candidate=changed)
