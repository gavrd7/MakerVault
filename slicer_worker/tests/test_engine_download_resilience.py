"""Regression coverage for vanished publisher AppImages and Bambu release discovery."""
import errno
import hashlib
import io
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from slicer_worker import engine_installer_service as installer

BAMBU_VERSION = "02.09.02.65"
BAMBU_ASSET = "BambuStudio_ubuntu24.04-v02.09.02.65-20261208142859.AppImage"
BAMBU_SHA = "7a94fed5e851157dd6ec18877a7657dd6d6407284c592736d3144555ed5bc04c"
BAMBU_SIZE = 188738040


def release(version=BAMBU_VERSION, digest=BAMBU_SHA, name=BAMBU_ASSET, engine="bambustudio"):
    repo = installer.SUPPORTED[engine]
    return {
        "engine": engine, "version": version, "bundle_sha256": digest,
        "asset_size": BAMBU_SIZE,
        "bundle_url": f"https://github.com/{repo}/releases/download/v{version}/{name}",
    }


def publisher_document(version, *assets):
    return {
        "tag_name": "v" + version, "draft": False, "prerelease": False,
        "assets": [{"name": row["bundle_url"].rsplit("/", 1)[1],
                    "size": row["asset_size"], "digest": "sha256:" + row["bundle_sha256"],
                    "browser_download_url": row["bundle_url"]} for row in assets],
    }


class ResilienceTests(unittest.TestCase):
    def setUp(self):
        for key, value in (
            ("RELEASE_CACHE", {"time": 0.0, "items": []}),
            ("MISSING_DOWNLOADS", {}), ("GITHUB_RETRY_AT", 0),
            ("CATALOGUE_REFRESHING", False), ("CATALOGUE_REFRESH_FAILED", False),
            ("CATALOGUE_PARTIAL", []), ("OPERATIONS", {}),
        ):
            replacement = patch.object(installer, key, value)
            replacement.start()
            self.addCleanup(replacement.stop)

    def test_current_bambu_discovery_accepts_exact_ubuntu24_dot_and_not_ubuntu22_or_wildcard(self):
        published = release()
        previous = release("02.09.02.62", "a" * 64,
                           "BambuStudio_ubu24-v02.09.02.62-20261124164959.AppImage")
        invalid_version = "02.09.02.66"
        invalid = release(invalid_version, "b" * 64,
                          "BambuStudio_ubuntu24x04-v02.09.02.66-20261208142859.AppImage")
        old = publisher_document("02.08.02.61")  # publisher removed binary assets
        only_22 = release(name=BAMBU_ASSET.replace("ubuntu24.04", "ubuntu22.04"))
        documents = [publisher_document(BAMBU_VERSION, published, only_22),
                     publisher_document(previous["version"], previous),
                     publisher_document(invalid_version, invalid), old]
        # An older cached release must not be kept after a successful
        # source-only release response.
        installer.RELEASE_CACHE["items"] = [release("02.08.02.61", "c" * 64,
            "BambuStudio_ubuntu24.04-v02.08.02.61-20260820225108.AppImage")]
        with patch.object(installer, "SUPPORTED", {"bambustudio": "bambulab/BambuStudio"}), \
             patch.object(installer.platform, "machine", return_value="x86_64"), \
             patch.object(installer, "_request", side_effect=lambda _: io.BytesIO(json.dumps(documents).encode())):
            rows = installer.release_catalogue()
        self.assertEqual({row["version"] for row in rows}, {BAMBU_VERSION, previous["version"]})
        current = next(row for row in rows if row["version"] == BAMBU_VERSION)
        self.assertEqual(current["bundle_url"], published["bundle_url"])
        self.assertEqual(current["bundle_sha256"], BAMBU_SHA)
        self.assertEqual(current["asset_size"], BAMBU_SIZE)

    def test_missing_exact_download_preserves_other_versions_and_replacement(self):
        first, second = release(), release("02.09.02.62", "a" * 64, "other.AppImage")
        replacement = {**first, "bundle_sha256": "c" * 64}
        installer.RELEASE_CACHE["items"] = [first, second, replacement]
        installer.CATALOGUE_PARTIAL[:] = [first, second, replacement]
        installer.CATALOGUE_REFRESHING = True
        with tempfile.TemporaryDirectory() as temp, patch.object(
                installer.urllib.request, "build_opener") as opener:
            for status in (404, 410):
                with self.subTest(status=status):
                    opener.return_value.open.side_effect = HTTPError(
                        first["bundle_url"], status, "missing", {}, None)
                    with self.assertRaisesRegex(ValueError, "Existing installed versions are unchanged"):
                        installer._download(first, Path(temp) / "missing", lambda _: None)
                    self.assertEqual(installer.catalogue_response()["releases"], [second, replacement])
                    self.assertFalse((Path(temp) / "missing").exists())
            installer.CATALOGUE_REFRESHING = False
            installer.RELEASE_CACHE["time"] = time.monotonic()
            self.assertEqual(installer.release_catalogue(), [second, replacement])
            self.assertEqual(installer.catalogue_response()["releases"], [second, replacement])
            # The exact previously approved download may be offered again
            # after the bounded cooldown (publisher can restore it).
            with patch.object(installer.time, "monotonic",
                              return_value=time.monotonic() + installer.MISSING_DOWNLOAD_SECONDS + 1):
                self.assertEqual(installer.catalogue_response()["releases"], [first, second, replacement])

    def test_failed_upgrade_preserves_installed_versions_and_refuses_stale_retry(self):
        candidate = release()
        with tempfile.TemporaryDirectory() as temp:
            store = Path(temp)
            version = "02.09.02.62"
            root = store / "versions" / "bambustudio" / version
            binary = root / "squashfs-root" / "AppRun"
            binary.parent.mkdir(parents=True)
            binary.write_bytes(b"existing approved runtime")
            binary.chmod(0o755)
            approved = {"binary": str(binary), "version": version,
                        "binary_sha256": hashlib.sha256(binary.read_bytes()).hexdigest()}
            installer._write(store, {"schema_version": 1, "engines": {"bambustudio": approved}})
            active = (store / "active.json").read_bytes()
            previous = store / "previous.json"
            previous.write_bytes(active)
            installer.OPERATIONS["test"] = {"status": "queued"}
            with patch.object(installer, "STORE", store), \
                 patch.object(installer, "OPERATION_FILE", store / "installer-operations.json"), \
                 patch.object(installer.urllib.request, "build_opener") as opener:
                opener.return_value.open.side_effect = HTTPError(
                    candidate["bundle_url"], 404, "missing", {}, None)
                installer._install("test", candidate)
                self.assertEqual(installer.OPERATIONS["test"]["status"], "failed")
                self.assertIn("HTTP 404", installer.OPERATIONS["test"]["message"])
                self.assertEqual((store / "active.json").read_bytes(), active)
                self.assertEqual(previous.read_bytes(), active)
                self.assertEqual(set(root.parent.iterdir()), {root})
                self.assertEqual(binary.read_bytes(), b"existing approved runtime")
                # Installed inventory is independent of download metadata.
                self.assertEqual([row["version"] for row in installer.installed_versions(store)["bambustudio"]],
                                 [version])
                with patch.object(installer, "catalogue_response", return_value={"releases": [candidate]}):
                    # Race: catalogue already read just before a 404 invalidated it.
                    with self.assertRaisesRegex(ValueError, "temporarily unavailable"):
                        installer.start_install("bambustudio", BAMBU_VERSION, BAMBU_SHA)

    def test_disk_full_cleans_failed_stage_before_persisting_operation(self):
        candidate = release()
        with tempfile.TemporaryDirectory() as temp:
            store = Path(temp)
            installer.OPERATIONS["full"] = {"status": "queued"}
            def failed_download(_release, destination, _progress):
                destination.write_bytes(b"partial archive")
                raise OSError(errno.ENOSPC, "full")
            def journal():
                if installer.OPERATIONS["full"]["status"] == "failed":
                    self.assertFalse(list((store / "versions" / "bambustudio").glob(".stage-*")))
            with patch.object(installer, "STORE", store), \
                 patch.object(installer, "_download", side_effect=failed_download), \
                 patch.object(installer, "_persist_operations", side_effect=journal):
                installer._install("full", candidate)
            self.assertEqual(installer.OPERATIONS["full"]["status"], "failed")
            self.assertIn("Not enough free space", installer.OPERATIONS["full"]["message"])
            self.assertFalse((store / "active.json").exists())

    def test_journal_full_does_not_leave_a_phantom_queued_install(self):
        candidate = release()
        with patch.object(installer, "catalogue_response", return_value={"releases": [candidate]}), \
             patch.object(installer, "_persist_operations", side_effect=OSError(errno.ENOSPC, "full")), \
             patch.object(installer, "Thread") as thread:
            with self.assertRaisesRegex(ValueError, "Check free space"):
                installer.start_install("bambustudio", BAMBU_VERSION, BAMBU_SHA)
        self.assertEqual(installer.OPERATIONS, {})
        thread.assert_not_called()

    def test_transient_http_error_does_not_hide_verified_asset(self):
        candidate = release()
        with tempfile.TemporaryDirectory() as temp, patch.object(
                installer.urllib.request, "build_opener") as opener:
            for status in (403, 429, 503):
                with self.subTest(status=status):
                    opener.return_value.open.side_effect = HTTPError(
                        candidate["bundle_url"], status, "temporary", {}, None)
                    with self.assertRaisesRegex(ValueError, "temporarily unavailable"):
                        installer._download(candidate, Path(temp) / "download", lambda _: None)
                    self.assertEqual(installer.MISSING_DOWNLOADS, {})

    def test_rate_limit_fallback_cannot_resurrect_recently_missing_asset(self):
        candidate = next(row for row in installer._reviewed_rate_limit_fallback()
                         if row["engine"] == "bambustudio" and row["version"] == "02.09.02.62")
        installer.GITHUB_RETRY_AT = time.time() + 60
        installer._mark_download_missing(candidate)
        with patch.object(installer.platform, "machine", return_value="x86_64"), \
             patch.object(installer, "_reviewed_orca_release", return_value=None), \
             patch.object(installer, "discover_official_prusa_versions", return_value=[]), \
             patch.object(installer, "discover_community_anycubic_candidates", return_value=[]), \
             patch.object(installer, "discover_official_anycubic_versions", return_value=[]), \
             patch.object(installer, "_request", side_effect=URLError("rate limit")):
            rows = installer.release_catalogue()
        self.assertTrue(any(row["engine"] == "bambustudio" and row["version"] == installer.BAMBU_VERSION for row in rows))
        self.assertFalse(any(row["engine"] == "bambustudio" and row["version"] == candidate["version"] for row in rows))
