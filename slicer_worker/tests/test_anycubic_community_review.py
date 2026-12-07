import unittest
from copy import deepcopy

from slicer_worker.anycubic_community_review import (
    REVIEWED_207, REVIEWED_SUITE_207, reviewed_community_offline_receipt,
)
from slicer_worker.anycubic_community_policy import (
    eligible_community_candidates,
)
from slicer_worker.anycubic_community_distribution import community_candidates


def make_reviewed_release(version="2.0.0.7"):
    provider = "MineTech13/anycubic-slicer-next"
    if version != "2.0.0.7":
        return None
    tag = "v" + version
    name = f"AnycubicSlicer-{version}-x86_64.AppImage"
    result = community_candidates(provider, [{
        "tag_name": tag, "draft": False, "prerelease": False,
        "assets": [{"name": name,
                    "digest": "sha256:" + REVIEWED_207["archive_sha256"],
                    "size": 144144888,
                    "browser_download_url":
                        f"https://github.com/{provider}/releases/download/{tag}/{name}"}],
    }])
    return eligible_community_candidates(result)[0]


def make_candidate():
    return {
        "archive_sha256": REVIEWED_207["archive_sha256"],
        "application_version": "2.0.0.7",
        "native_elf_sha256": REVIEWED_207["native_elf_sha256"],
        "payload_manifest_sha256": REVIEWED_207["raw_payload_manifest_sha256"],
        "launcher_sha256": REVIEWED_207["launcher_sha256"],
        "runtime_approved": False,
        "publisher_signature_verified": False,
    }


class CommunityOfflineReviewTests(unittest.TestCase):
    def setUp(self):
        self.release = make_reviewed_release()
        self.candidate = make_candidate()

    def reviewed(self, candidate=None):
        return reviewed_community_offline_receipt(
            self.release, self.candidate if candidate is None else candidate,
            installed_launcher_sha256=REVIEWED_207["launcher_sha256"])

    def test_exact_reviewed_suite_is_ready_to_be_admitted_without_physical_submission(self):
        receipt = self.reviewed()
        self.assertEqual(receipt["features"]["full_material_gcode"], "passed")
        self.assertEqual(receipt["features"]["independent_support_models"], "passed")
        self.assertEqual(receipt["features"]["negative_volumes"], "passed")
        self.assertEqual(receipt["features"]["painted_negative_region"], "passed")
        self.assertEqual(receipt["features"]["painted_positive_region"], "passed")
        self.assertEqual(receipt["features"]["tower_flush_volume_effect"], "passed")
        self.assertEqual(receipt["features"]["flush_volume_effect"], "failed")
        self.assertEqual(receipt["features"]["combined_features"], "failed")
        self.assertEqual(receipt["features"]["printer_submission"], "not_tested")
        self.assertEqual(receipt["features"]["semantic_paint_combinations"], "passed")
        self.assertEqual(receipt["features"]["two_model_painted_semantics"], "passed")
        self.assertEqual(receipt["features"]["two_model_painted_shared_layers"], "passed")
        self.assertEqual(receipt["features"]["two_model_painted_independent_layers"], "passed")
        self.assertFalse(receipt["complete_feature_parity"])

    def test_any_source_or_artifact_change_revokes_review(self):
        for name, value in [
            ("native_elf_sha256", "a"*64),
            ("raw_payload_manifest_sha256", "a"*64),
            ("archive_sha256", "a"*64),
            ("launcher_sha256", "a"*64),
        ]:
            with self.subTest(field=name):
                candidate = deepcopy(self.candidate)
                field = "payload_manifest_sha256" if name == "raw_payload_manifest_sha256" else name
                candidate[field] = value
                with self.assertRaises(ValueError):
                    self.reviewed(candidate)
        with self.assertRaises(ValueError):
            reviewed_community_offline_receipt(
                self.release, self.candidate, installed_launcher_sha256="a"*64)

    def test_ci_diagnostic_is_not_a_publisher_signature(self):
        for field in ("runtime_approved", "publisher_signature_verified"):
            candidate = {**self.candidate, field: True}
            with self.assertRaises(ValueError):
                self.reviewed(candidate)
