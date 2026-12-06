import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from slicer_worker.anycubic_community_policy import (
    REVIEWED_ARCHIVES, eligible_community_candidates,
)
from slicer_worker.anycubic_community_distribution import community_candidates


class ReviewedCommunityInstallerTests(unittest.TestCase):
    def release(self):
        provider, version = "MineTech13/anycubic-slicer-next", "2.0.0.7"
        digest, size = REVIEWED_ARCHIVES[(provider, version)]
        name = f"AnycubicSlicer-{version}-x86_64.AppImage"
        tag = "v" + version
        return eligible_community_candidates(community_candidates(provider, [{
            "tag_name": tag, "draft": False, "prerelease": False,
            "assets": [{
                "name": name, "digest": "sha256:" + digest,
                "size": size, "browser_download_url":
                    f"https://github.com/{provider}/releases/download/{tag}/{name}",
            }],
        }]))[0]

    def test_dispatches_only_community_release_to_community_installer(self):
        from slicer_worker.engine_installer_service import _install
        with patch("slicer_worker.engine_installer_service._install_community_anycubic") as community, patch(
                "slicer_worker.engine_installer_service._install_official_anycubic") as official:
            row = self.release()
            _install("operation", row)
            community.assert_called_once_with("operation", row)
            official.assert_not_called()

    def test_invalid_release_fails_before_network_or_store_mutation(self):
        from slicer_worker.engine_installer_service import _install_community_anycubic
        with TemporaryDirectory() as tmp, patch(
                "slicer_worker.engine_installer_service.STORE", Path(tmp)), patch(
                "slicer_worker.engine_installer_service._download") as download:
            row = {**self.release(), "bundle_sha256": "e"*64}
            _install_community_anycubic("missing", row)
            download.assert_not_called()
            self.assertFalse((Path(tmp) / "versions/anycubicslicernext").exists())
