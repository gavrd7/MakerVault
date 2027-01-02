"""Regression checks for official source comparison: never feature promotion."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from verify_anycubic_official_recovery import (
    OFFICIAL_EXTRAS, OFFICIAL_MANIFEST, REVIEWED_207, verify_source_comparison,
)


class OfficialRecoveryTests(unittest.TestCase):
    def compare(self, *, changed=(), only_left=OFFICIAL_EXTRAS, only_right=(),
                official_manifest=OFFICIAL_MANIFEST,
                launcher_sha256=REVIEWED_207["launcher_sha256"]):
        official = {"files": {"official": {}},
                    "native_elf_sha256": REVIEWED_207["native_elf_sha256"]}
        community = {"files": {"community": {}}}
        comparison = {"native_elf_matches": True, "changed": list(changed),
                      "only_left": list(only_left), "only_right": list(only_right),
                      "identical_native_files": 2419, "native_payload_matches": False,
                      "runtime_approved": False, "publisher_signature_verified": False}
        with patch("verify_anycubic_official_recovery.native_manifest_sha256",
                   side_effect=[official_manifest, REVIEWED_207["raw_payload_manifest_sha256"]]), \
             patch("verify_anycubic_official_recovery.compare_native_payloads",
                   return_value=comparison):
            return verify_source_comparison(official, community, launcher_sha256=launcher_sha256)

    def test_expected_packaging_only_extras_do_not_transfer_approval(self):
        report = self.compare()
        self.assertFalse(report["runtime_approved"])
        self.assertFalse(report["publisher_signature_verified"])
        self.assertFalse(report["native_payload_matches"])

    def test_changed_library_rejected(self):
        with self.assertRaises(ValueError):
            self.compare(changed=["lib/libMachMQTT.so"])

    def test_missing_or_unexpected_file_rejected(self):
        for kwargs in ({"only_right": ["resources/profiles/Anycubic.json"]},
                       {"only_left": [*OFFICIAL_EXTRAS, "lib/injected.so"]}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.compare(**kwargs)

    def test_manifest_or_launcher_change_rejected(self):
        for kwargs in ({"official_manifest": "0" * 64},
                       {"launcher_sha256": "0" * 64}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.compare(**kwargs)


if __name__ == "__main__":
    unittest.main()
