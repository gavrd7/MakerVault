"""Pinned Cura release admission cannot be driven by untrusted browser URLs."""
from copy import deepcopy
import unittest

from slicer_worker.cura_official_distribution import (
    inspect_cura_official_release, CuraReleaseIdentityError,
)

VERSION = "5.14.0"
NAME = "UltiMaker-Cura-5.14.0-linux-X64.AppImage"
BASE = "https://github.com/Ultimaker/Cura/releases/download/5.14.0/"


def official():
    return {
        "tag_name": VERSION, "draft": False, "prerelease": False,
        "assets": [
            {"name": NAME, "id": 11, "size": 370960888,
             "digest": "sha256:" + "a" * 64,
             "browser_download_url": BASE + NAME},
            {"name": NAME + ".asc", "id": 12, "size": 488,
             "digest": "sha256:" + "b" * 64,
             "browser_download_url": BASE + NAME + ".asc"},
        ],
    }


class CuraOfficialDistributionTests(unittest.TestCase):
    def test_exact_release_pair_carries_independent_digests(self):
        record = inspect_cura_official_release(official(), VERSION)
        self.assertEqual(record.version, VERSION)
        self.assertEqual(record.source, "Ultimaker/Cura")
        self.assertEqual(record.image_url, BASE + NAME)
        self.assertEqual(record.image_sha256, "a" * 64)
        self.assertEqual(record.signature_sha256, "b" * 64)
        self.assertEqual(record.image_size, 370960888)

    def test_release_identity_is_not_guessed_from_asset_label(self):
        for variant in (
            {"tag_name": "5.14.0-rc"},
            {"draft": True},
            {"prerelease": True},
        ):
            release = official()
            release.update(variant)
            with self.subTest(variant=variant), self.assertRaises(CuraReleaseIdentityError):
                inspect_cura_official_release(release, VERSION)

    def test_signature_missing_or_mismatched_digests_fail_closed(self):
        for mutate in (
            lambda x: x["assets"].pop(),
            lambda x: x["assets"].append(deepcopy(x["assets"][0])),
            lambda x: x["assets"][0].update(digest=None),
            lambda x: x["assets"][1].update(digest="sha256:" + "Z" * 64),
            lambda x: x["assets"][0].update(size=2 * 1024**3),
            lambda x: x["assets"][1].update(size=0),
            lambda x: x["assets"][1].update(id=True),
            lambda x: x["assets"][0].update(
                browser_download_url="https://unverified.example/image"),
            lambda x: x["assets"][1].update(
                browser_download_url=BASE + NAME + ".asc?token=redirection"),
        ):
            release = official()
            mutate(release)
            with self.subTest(release=release), self.assertRaises(CuraReleaseIdentityError):
                inspect_cura_official_release(release, VERSION)

    def test_invalid_version_never_selects_latest_alias(self):
        for value in ("latest", "5.14.0-rc", "v5.14.0", "../5.14.0", "", "5.14"):
            with self.subTest(version=value), self.assertRaises(CuraReleaseIdentityError):
                inspect_cura_official_release(official(), value)
