"""Version discovery with intentionally restricted stock OrcaSlicer releases.

A published release only qualifies for the installer when an official,
compatible Linux artifact provides an exact SHA-256 and size. No version is
approved for a feature merely by appearing here.
"""
import io
import json
import unittest
from unittest.mock import patch

from slicer_worker import engine_installer_service as installer


class NativeReleaseVersionParityTests(unittest.TestCase):
    def setUp(self):
        installer.RELEASE_CACHE["items"] = []
        installer.RELEASE_CACHE["time"] = 0
        # General engine-discovery fixtures must remain deterministic and
        # must not fetch real Anycubic publisher or community releases.
        for name in ("discover_official_anycubic_versions",
                     "discover_community_anycubic_candidates"):
            fixture = patch.object(installer, name, return_value=[])
            fixture.start()
            self.addCleanup(fixture.stop)

    def test_elegoo_and_snapmaker_discover_stable_versions(self):
        # Use a synthetic, unpinned future version for the dynamic-discovery
        # fixture. Exact 2.4.2 metadata is covered by the Snapmaker tests.
        publishers = {
            "elegooofficial/ElegooSlicer": (
                "v1.5.3.4", "ElegooSlicer_Linux_V1.5.3.4.AppImage", "1.5.3.4"),
            "Snapmaker/OrcaSlicer": (
                "v2.4.4", "Snapmaker_Orca_Linux_ubuntu_2404_V2.4.4.AppImage", "2.4.4"),
        }

        def official(url, **kwargs):
            matched = next(((publisher, tag, asset, version)
                            for publisher, (tag, asset, version) in publishers.items()
                            if "/repos/" + publisher + "/" in url), None)
            if not matched:
                return io.BytesIO(b"[]")
            publisher, tag, asset, _version = matched
            release = {
                "tag_name": tag, "draft": False, "prerelease": False,
                "assets": [{
                    "name": asset, "size": 135_000_000,
                    "digest": "sha256:" + "1" * 64,
                    "browser_download_url":
                        f"https://github.com/{publisher}/releases/download/{tag}/{asset}",
                }],
            }
            return io.BytesIO(json.dumps([release]).encode())

        with patch.object(installer.platform, "machine", return_value="x86_64"), patch.object(
            installer, "_reviewed_orca_release", return_value=None
        ), patch.object(installer, "_request", side_effect=official):
            found = installer.release_catalogue()
        for publisher, (_tag, _asset, version) in publishers.items():
            engine = {
                "elegooofficial/ElegooSlicer": "elegooslicer",
                "Snapmaker/OrcaSlicer": "snapmakerorca",
            }[publisher]
            self.assertTrue(
                any(row["engine"] == engine and row["version"] == version for row in found),
                f"{engine} {version} was not discovered")
        self.assertTrue(all(row["bundle_sha256"] == "1" * 64 for row in found))

    def test_unreviewed_stock_orca_version_is_not_offered(self):
        version = "2.5.3"
        filename = f"OrcaSlicer_Linux_AppImage_Ubuntu2404_V{version}.AppImage"
        response = [{
            "tag_name": "v" + version, "draft": False, "prerelease": False,
            "assets": [{
                "name": filename, "size": 135_000_000,
                "digest": "sha256:" + "1" * 64,
                "browser_download_url":
                    f"https://github.com/OrcaSlicer/OrcaSlicer/releases/download/v{version}/{filename}",
            }],
        }]
        def upstream(url, **kwargs):
            if "OrcaSlicer/OrcaSlicer" in url:
                return io.BytesIO(json.dumps(response).encode())
            return io.BytesIO(b"[]")
        with patch.object(installer.platform, "machine", return_value="x86_64"), patch.object(
            installer, "_reviewed_orca_release", return_value=None
        ), patch.object(installer, "_request", side_effect=upstream):
            items = installer.release_catalogue()
        self.assertFalse(any(row["engine"] == "orcaslicer" and row["version"] == version for row in items))

    def test_missing_digest_excludes_only_affected_release(self):
        def official(url, **kwargs):
            if "elegooofficial/ElegooSlicer" not in url:
                return io.BytesIO(b"[]")
            version = "1.5.3.4"
            return io.BytesIO(json.dumps([{
                "tag_name": "v" + version, "draft": False, "prerelease": False,
                "assets": [{
                    "name": f"ElegooSlicer_Linux_V{version}.AppImage",
                    "size": 153_848_312, "digest": None,
                    "browser_download_url":
                        f"https://github.com/elegooofficial/ElegooSlicer/releases/download/v{version}/ElegooSlicer_Linux_V{version}.AppImage",
                }],
            }]).encode())
        with patch.object(installer.platform, "machine", return_value="x86_64"), patch.object(
            installer, "_reviewed_orca_release", return_value=None
        ), patch.object(installer, "_request", side_effect=official):
            releases = installer.release_catalogue()
        self.assertFalse(any(x["engine"] == "elegooslicer" for x in releases))

    def test_installer_version_validation_uses_published_release_identity(self):
        assert installer.ELEGOO_RELEASE_VERSION.fullmatch("1.5.3.4")
        assert installer.ELEGOO_RELEASE_VERSION.fullmatch("1.5.3.5")
        assert installer.VERSION.fullmatch("2.5.3")
        assert installer.VERSION.fullmatch("2.4.2")
        self.assertIsNone(installer.ELEGOO_RELEASE_VERSION.fullmatch("1.5.3.5-rc"))
