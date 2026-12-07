"""Candidate-only official Cura release selection tests."""
from django.test import SimpleTestCase
from core.slicer_cura_official_release import (
    CuraReleaseError, inspect_official_release,
)


class CuraReleaseTests(SimpleTestCase):
    def setUp(self):
        self.release = {
            "tag_name": "5.14.0", "draft": False, "prerelease": False,
            "assets": [
                {"id": 10, "name": "UltiMaker-Cura-5.14.0-linux-X64.AppImage"},
                {"id": 11, "name": "UltiMaker-Cura-5.14.0-linux-X64.AppImage.asc"},
                {"id": 12, "name": "UltiMaker-Cura-5.14.0-macos-ARM64.dmg"},
            ],
        }

    def test_exact_stable_release_candidate(self):
        found = inspect_official_release(self.release, "5.14.0")
        self.assertEqual(found.version, "5.14.0")
        self.assertEqual(found.appimage_asset_id, 10)
        self.assertEqual(found.signature_asset_id, 11)

    def test_prerelease_and_mismatched_tag_fail_closed(self):
        for key, value in (("prerelease", True), ("draft", True),
                           ("tag_name", "5.14.0-beta.1")):
            release = {**self.release, key: value}
            with self.subTest(key=key), self.assertRaises(CuraReleaseError):
                inspect_official_release(release, "5.14.0")

    def test_signature_required_and_duplicate_assets_rejected(self):
        with self.assertRaises(CuraReleaseError):
            inspect_official_release(
                {**self.release, "assets": self.release["assets"][:1]}, "5.14.0"
            )
        with self.assertRaises(CuraReleaseError):
            inspect_official_release(
                {**self.release, "assets": self.release["assets"] + [self.release["assets"][0]]}, "5.14.0"
            )

    def test_no_cross_version_or_unchecked_identifier(self):
        with self.assertRaises(CuraReleaseError):
            inspect_official_release(self.release, "5.13.0")
        with self.assertRaises(CuraReleaseError):
            inspect_official_release(self.release, "../5.14.0")
