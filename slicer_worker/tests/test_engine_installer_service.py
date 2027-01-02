"""Offline tests for the isolated browser engine-installer service."""
import hashlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from slicer_worker import engine_installer_service as installer


def release():
    return [{
        "tag_name": "v7.3.1", "name": "Creality Print 7.3.1",
        "draft": False, "prerelease": False,
        "assets": [{
            "name": "CrealityPrint-V7.3.1.6378-x86_64-Release.AppImage",
            "size": 191511032, "digest": "sha256:" + "b" * 64,
            "browser_download_url":
                "https://github.com/CrealityOfficial/CrealityPrint/releases/"
                "download/v7.3.1/CrealityPrint-V7.3.1.6378-x86_64-Release.AppImage",
        }],
    }]


class ProfileMetadataTests(unittest.TestCase):
    @patch.object(installer, "_request")
    def test_exact_official_release_and_tag_paths(self, request):
        for repo, ref in (("prusa3d/PrusaSlicer", "version_2.9.8"),
                          ("prusa3d/PrusaSlicer", "version_3.0.0-beta1"),
                          ("Snapmaker/OrcaSlicer", "V2.5.0-beta"),
                          ("CrealityOfficial/CrealityPrint", "v7.3.2"),
                          ("bambulab/BambuStudio", "v02.09.02.62"),
                          ("Snapmaker/OrcaSlicer", "v2.4.1"),
                          ("elegooofficial/ElegooSlicer", "v1.5.3.5")):
            for prefix in ("releases/tags/", "git/ref/tags/"):
                with self.subTest(repo=repo, ref=ref, prefix=prefix):
                    request.return_value = io.BytesIO(b'{"tag_name":"ok","ignored":true}')
                    self.assertEqual(installer._profile_metadata(repo, prefix + ref),
                                     {"tag_name": "ok"})
                    request.assert_called_with("https://api.github.com/repos/" + repo + "/" + prefix + ref)

    @patch.object(installer, "_request")
    def test_rejects_nonexact_or_untrusted_paths_without_network(self, request):
        for repo, resource in (("prusa3d/PrusaSlicer", "releases/tags/version_2x9x8"),
                               ("prusa3d/PrusaSlicer", "releases/tags/version_2.9.8?x=1"),
                               ("prusa3d/PrusaSlicer", "releases/tags/../latest"),
                               ("prusa3d/PrusaSlicer", "releases/tags/version_3.0.0-beta1/../latest"),
                               ("prusa3d/PrusaSlicer", "releases/tags/version_3.0.0-nightly"),
                               ("someone/PrusaSlicer", "releases/tags/version_2.9.8")):
            with self.subTest(resource=resource):
                with self.assertRaises(ValueError):
                    installer._profile_metadata(repo, resource)
        request.assert_not_called()


class DownloadProgressTests(unittest.TestCase):
    def test_download_reports_each_percentage_once_and_still_checks_bytes(self):
        class ShortReadResponse(io.BytesIO):
            def read(self, size=-1):
                return super().read(min(size, 1024))

        body = b"0" * (256 * 1024)
        release = {
            "bundle_url": "https://github.com/example/engine/releases/download/v1/engine.AppImage",
            "bundle_sha256": hashlib.sha256(body).hexdigest(),
            "asset_size": len(body),
        }
        with TemporaryDirectory() as tmp, patch.object(
            installer.urllib.request, "build_opener",
        ) as build_opener:
            target = Path(tmp) / "runtime"
            build_opener.return_value.open.return_value = ShortReadResponse(body)
            progress = []
            installer._download(release, target, progress.append)
            self.assertEqual(progress, list(range(66)))
            self.assertEqual(target.read_bytes(), body)

            build_opener.return_value.open.return_value = ShortReadResponse(b"1" * len(body))
            with self.assertRaisesRegex(ValueError, "failed SHA-256 verification"):
                installer._download(release, Path(tmp) / "mismatch", lambda _: None)


class ImmediateCompletionTests(unittest.TestCase):
    def test_fast_worker_still_acknowledges_a_queued_install_or_uninstall(self):
        def complete_immediately(op_id, *_args):
            installer.OPERATIONS[op_id]["status"] = "completed"

        class InlineThread:
            def __init__(self, *, target, args, daemon):
                self.args = args

            def start(self):
                complete_immediately(*self.args)

        approved = {"engine": "prusaslicer", "version": "2.9.8", "bundle_sha256": "b" * 64}
        with (patch.object(installer, "OPERATIONS", {}),
              patch.object(installer, "_persist_operations"),
              patch.object(installer, "Thread", InlineThread),
              patch.object(installer, "catalogue_response", return_value={"releases": [approved]}),
              patch.object(installer, "release_catalogue", side_effect=AssertionError("No network discovery during admission")),
              patch.object(installer, "installed_versions", return_value={"prusaslicer": [approved]})):
            for request in (lambda: installer.start_install("prusaslicer", "2.9.8", "b" * 64),
                            lambda: installer.start_lifecycle("prusaslicer", "all", "uninstall")):
                response = request()
                self.assertEqual(response["status"], "queued")
                self.assertEqual(installer.OPERATIONS[response["id"]]["status"], "completed")


class InstallerTests(unittest.TestCase):
    def setUp(self):
        installer.RELEASE_CACHE["items"] = []
        installer.RELEASE_CACHE["time"] = 0
        installer.RELEASE_CACHE["failed"] = False
        installer.RELEASE_CACHE["retry_at"] = 0
        # The general GitHub catalogue tests must never call the official
        # Anycubic publisher CDN. Dedicated distribution tests cover it.
        publisher = patch.object(installer, "discover_official_anycubic_versions",
                                 return_value=[])
        publisher.start()
        self.addCleanup(publisher.stop)
        community = patch.object(installer, "discover_community_anycubic_candidates",
                                 return_value=[])
        community.start()
        self.addCleanup(community.stop)

    def test_gui_token_is_encrypted_and_authenticated(self):
        token = "github_pat_" + "a" * 48
        with TemporaryDirectory() as tmp, \
             patch.object(installer, "STORE", Path(tmp)), \
             patch.object(installer, "TOKEN", "installer-secret-" + "b" * 48), \
             patch.dict("os.environ", {"MAKERVAULT_GITHUB_TOKEN": ""}), \
             patch.object(installer, "GITHUB_RETRY_AT", 0):
            installer._set_github_token(token)
            path = Path(tmp) / ".github-api-token"
            first = path.read_bytes()
            self.assertTrue(first.startswith(installer.GITHUB_TOKEN_MAGIC))
            self.assertNotIn(token.encode(), first)
            self.assertEqual(path.stat().st_mode & 0o077, 0)
            self.assertEqual(installer._github_token(), token)
            installer._set_github_token(token)
            self.assertNotEqual(first, path.read_bytes())
            with patch.object(installer, "TOKEN", "different-secret-" + "c" * 48):
                self.assertEqual(installer._github_token(), "")
            raw = path.read_bytes()
            path.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
            self.assertEqual(installer._github_token(), "")
            installer._set_github_token("")
            self.assertFalse(path.exists())

    def test_legacy_plaintext_is_not_used(self):
        with TemporaryDirectory() as tmp, \
             patch.object(installer, "STORE", Path(tmp)), \
             patch.dict("os.environ", {"MAKERVAULT_GITHUB_TOKEN": ""}):
            path = Path(tmp) / ".github-api-token"
            path.write_text("github_pat_" + "a" * 48)
            path.chmod(0o600)
            self.assertEqual(installer._github_token(), "")
            installer._discard_legacy_plaintext_github_token()
            self.assertFalse(path.exists())

    def test_rate_limit_reset_invalidates_even_recent_catalogue(self):
        installer.RELEASE_CACHE.update(time=100, failed=True, retry_at=200)
        with patch.object(installer.time, "monotonic", return_value=101), \
             patch.object(installer.time, "time", return_value=199):
            self.assertTrue(installer._catalogue_is_fresh())
        with patch.object(installer.time, "monotonic", return_value=102), \
             patch.object(installer.time, "time", return_value=200):
            self.assertFalse(installer._catalogue_is_fresh())
            with patch.object(installer, "CATALOGUE_REFRESHING", False), \
                 patch.object(installer, "CATALOGUE_PARTIAL", []), \
                 patch.object(installer, "Thread") as thread:
                self.assertEqual(installer.catalogue_response()["status"], "refreshing")
                thread.assert_called_once()

    def test_recovery_scheduler_does_not_need_browser(self):
        with patch.object(installer, "catalogue_response") as refresh, \
             patch.object(installer.time, "sleep", side_effect=InterruptedError):
            with self.assertRaises(InterruptedError):
                installer._catalogue_recovery_loop()
            refresh.assert_called_once()

    def test_catalogue_refresh_is_coalesced_and_recovers(self):
        from urllib.error import URLError
        previous = {"engine": "crealityprint", "version": "7.3.1"}
        installer.RELEASE_CACHE["items"] = [previous]
        with patch.object(installer, "CATALOGUE_REFRESHING", False), \
             patch.object(installer, "CATALOGUE_REFRESH_FAILED", False), \
             patch.object(installer, "CATALOGUE_PARTIAL", []), \
             patch.object(installer, "Thread") as thread, \
             patch.object(installer.platform, "machine", return_value="x86_64"), \
             patch.object(installer, "_reviewed_orca_release", return_value=None), \
             patch.object(installer, "discover_official_prusa_versions", return_value=[]), \
             patch.object(installer, "_request", side_effect=URLError("offline")) as request:
            for _ in range(3):
                self.assertEqual(installer.catalogue_response(),
                                 {"releases": [previous], "status": "refreshing"})
            thread.assert_called_once()
            request.assert_not_called()
            installer._catalogue_background_refresh()
            self.assertFalse(installer.CATALOGUE_REFRESHING)
            self.assertEqual(installer.catalogue_response(),
                             {"releases": [previous], "status": "available"})
            installer.RELEASE_CACHE["time"] = 0
            self.assertEqual(installer.catalogue_response()["status"], "refreshing")
            self.assertEqual(thread.call_count, 2)
            request.side_effect = None
            request.return_value = io.BytesIO(b"[]")
            # Each provider gets a fresh response stream.
            request.side_effect = lambda *args, **kwargs: io.BytesIO(b"[]")
            installer._catalogue_background_refresh()
            self.assertFalse(installer.CATALOGUE_REFRESHING)
            self.assertEqual(installer.catalogue_response(),
                             {"releases": [], "status": "empty"})

    def test_rate_limited_github_does_not_hide_independent_prusa(self):
        from urllib.error import HTTPError
        prusa = {"engine": "prusaslicer", "version": "2.9.7",
                 "bundle_sha256": "a" * 64, "source": "official-flathub"}
        def rate_limited(url, **kwargs):
            raise HTTPError(url, 403, "API rate limit exceeded", {}, None)
        with patch.object(installer.platform, "machine", return_value="x86_64"), \
             patch.object(installer, "_reviewed_orca_release", return_value=None), \
             patch.object(installer, "discover_official_prusa_versions",
                          return_value=[prusa]), \
             patch.object(installer, "_request", side_effect=rate_limited):
            self.assertEqual(installer.release_catalogue(), [prusa])

    def test_empty_catalogue_is_cached_during_upstream_outage(self):
        from urllib.error import URLError
        with patch.object(installer.platform, "machine", return_value="x86_64"), \
             patch.object(installer, "_reviewed_orca_release", return_value=None), \
             patch.object(installer, "discover_official_prusa_versions",
                          return_value=[]), \
             patch.object(installer, "_request", side_effect=URLError("offline")) as request:
            self.assertEqual(installer.release_catalogue(), [])
            count = request.call_count
            self.assertGreater(count, 0)
            self.assertEqual(installer.release_catalogue(), [])
            self.assertEqual(request.call_count, count)

    def test_official_github_release_digest_is_required(self):
        with patch.object(installer.platform, "machine", return_value="x86_64"), \
             patch.object(installer, "_request",
                          return_value=io.BytesIO(json.dumps(release()).encode())):
            result = installer.release_catalogue()
        self.assertEqual(result[0]["engine"], "crealityprint")
        self.assertEqual(result[0]["version"], "7.3.1")
        self.assertEqual(result[0]["bundle_sha256"], "b" * 64)
        self.assertEqual(result[0]["architecture"], "linux/amd64")
        self.assertEqual(len(result), 1)

    def test_external_host_and_missing_digest_cannot_be_installed(self):
        invalid = release()
        invalid[0]["assets"][0]["browser_download_url"] = "https://evil.example/fake.AppImage"
        with patch.object(installer.platform, "machine", return_value="x86_64"), \
             patch.object(installer, "_request",
                          return_value=io.BytesIO(json.dumps(invalid).encode())):
            self.assertEqual(installer.release_catalogue(), [])
        installer.RELEASE_CACHE["items"] = []
        installer.RELEASE_CACHE["time"] = 0
        invalid = release()
        invalid[0]["assets"][0]["digest"] = None
        with patch.object(installer, "_request",
                          return_value=io.BytesIO(json.dumps(invalid).encode())):
            self.assertEqual(installer.release_catalogue(), [])

    def test_catalogue_refresh_uses_cache_during_progress_polling(self):
        with patch.object(installer.platform, "machine", return_value="x86_64"), \
             patch.object(installer, "_request",
                          return_value=io.BytesIO(json.dumps(release()).encode())) as request:
            self.assertEqual(installer.release_catalogue(), installer.release_catalogue())
            # Only native-qualified release providers are polled; the
            # Snapmaker fork remains gated after its real CLI crash.
            # Stable Prusa uses official Flathub/OSTree; the optional reviewed
            # Prusa 3 beta adds exactly one pinned GitHub metadata request.
            from slicer_worker.prusa3_release_policy import APPROVED_ASSET
            qualified = len(installer.SUPPORTED) - 2 - int(not installer.SNAPMAKER_NATIVE_VERIFIED)
            expected_beta = int(APPROVED_ASSET is not None)
            self.assertEqual(request.call_count, qualified + len(installer.REVIEWED_ORCA_DOWNLOADS) + len(installer.APPROVED_ORCA) + expected_beta)
            if APPROVED_ASSET:
                beta_url = f"https://api.github.com/repos/gavrd7/MakerVault/releases/tags/{APPROVED_ASSET[0]}"
                self.assertEqual(sum(call.args[0] == beta_url for call in request.call_args_list), 1)

    def test_bambu_is_listed_normally_with_verified_upstream_digest(self):
        from io import BytesIO

        def github(url, **kwargs):
            if "bambulab/BambuStudio" in url:
                payload = {
                    "tag_name": "v" + installer.BAMBU_VERSION,
                    "draft": False, "prerelease": False,
                    "assets": [{
                        "name": installer.BAMBU_ASSET,
                        "size": 270000000,
                        "digest": "sha256:" + installer.BAMBU_APPIMAGE_SHA256,
                        "browser_download_url":
                            "https://github.com/bambulab/BambuStudio/releases/download/v"
                            + installer.BAMBU_VERSION + "/" + installer.BAMBU_ASSET,
                    }],
                }
                return BytesIO(json.dumps(payload).encode())
            return BytesIO(json.dumps(release()).encode())
        with patch.object(installer.platform, "machine", return_value="x86_64"), \
             patch.object(installer, "_request", side_effect=github):
            rows = installer.release_catalogue()
        bambu = [row for row in rows if row["engine"] == "bambustudio"]
        self.assertEqual(len(bambu), 1)
        self.assertEqual(bambu[0]["version"], installer.BAMBU_VERSION)
        self.assertEqual(bambu[0]["bundle_sha256"], installer.BAMBU_APPIMAGE_SHA256)
        self.assertEqual(bambu[0]["binary_sha256"], installer.BAMBU_RUNTIME_SHA256)
        self.assertIn("crealityprint", {row["engine"] for row in rows})
        installer.RELEASE_CACHE["items"] = []
        installer.RELEASE_CACHE["time"] = 0
        def altered(url, **kwargs):
            response = github(url, **kwargs)
            if "bambulab/BambuStudio" not in url:
                return response
            payload = json.loads(response.read())
            payload["assets"][0]["digest"] = "sha256:" + "0" * 64
            return BytesIO(json.dumps(payload).encode())
        with patch.object(installer.platform, "machine", return_value="x86_64"), \
             patch.object(installer, "_request", side_effect=altered):
            rows = installer.release_catalogue()
        self.assertNotIn("bambustudio", {row["engine"] for row in rows})
        self.assertIn("crealityprint", {row["engine"] for row in rows})

    def test_official_orca_255_requires_pinned_release_and_keeps_older_choices(self):
        version = installer.ORCA_255_VERSION
        tag = "v" + version
        asset = installer.ORCA_255_ASSET
        sha = installer.ORCA_255_SHA256
        url = f"https://github.com/OrcaSlicer/OrcaSlicer/releases/download/{tag}/{asset}"
        exact = {"name": asset, "size": installer.ORCA_255_SIZE,
                 "digest": "sha256:" + sha, "browser_download_url": url}
        official = {"tag_name": tag, "draft": False, "prerelease": False, "assets": [exact]}

        def discover(document):
            installer.RELEASE_CACHE["time"] = 0
            installer.RELEASE_CACHE["items"] = []
            def upstream(path, **kwargs):
                if path.endswith(f"/OrcaSlicer/OrcaSlicer/releases/tags/{tag}"):
                    return io.BytesIO(json.dumps(document).encode())
                return io.BytesIO(b"[]")
            with (patch.object(installer.platform, "machine", return_value="x86_64"),
                  patch.object(installer, "_reviewed_orca_release", return_value=None),
                  patch.object(installer, "discover_official_prusa_versions", return_value=[]),
                  patch.object(installer, "_request", side_effect=upstream)):
                return [row for row in installer.release_catalogue()
                        if row["engine"] == "orcaslicer" and row["version"] == version]
        rows = discover(official)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["bundle_url"], url)
        self.assertEqual(rows[0]["bundle_sha256"], sha)
        self.assertEqual(rows[0]["binary_sha256"], sha)
        for changes in ({"tag_name": "v2.5.6"}, {"draft": True}, {"prerelease": True},
                        {"assets": [exact, exact]},
                        {"assets": [{**exact, "size": exact["size"] + 1}]},
                        {"assets": [{**exact, "digest": "sha256:" + "0" * 64}]},
                        {"assets": [{**exact, "browser_download_url": "https://example.org/a"}]}):
            with self.subTest(changes=changes):
                self.assertEqual(discover({**official, **changes}), [])
        self.assertEqual(set(installer.REVIEWED_ORCA_DOWNLOADS), {"2.5.3", "2.5.4"})
        self.assertEqual(installer.REVIEWED_ORCA_VERSION, "2.5.0")
        self.assertIn("2.4.2", installer.APPROVED_ORCA)

    def test_new_official_orca_versions_discover_through_catalogue(self):
        def row(version, prerelease=False):
            tag = "v" + version
            name = f"OrcaSlicer_Linux_AppImage_Ubuntu2404_V{version}.AppImage"
            return {"tag_name": tag, "draft": False, "prerelease": prerelease,
                    "assets": [{"name": name, "size": 200_000_000,
                                "digest": "sha256:" + "a" * 64,
                                "browser_download_url": f"https://github.com/OrcaSlicer/OrcaSlicer/releases/download/{tag}/{name}"}]}
        stable, beta = row("2.5.6"), row("2.6.0-beta1", True)
        wrong = row("2.6.1")
        wrong["assets"][0]["browser_download_url"] = "https://example.invalid/file"
        docs = [stable, beta, wrong, row("2.5.4"), row("2.5.5-beta", True),
                row("2.6.2-beta1"), {**row("2.7.0"), "draft": True},
                row("2.7.1"), row("2.7.1"), {"tag_name": "nightly-builds"}]
        def upstream(path, **kwargs):
            if path.endswith("/OrcaSlicer/OrcaSlicer/releases?per_page=100"):
                return io.BytesIO(json.dumps(docs).encode())
            return io.BytesIO(b"[]")
        with (patch.object(installer.platform, "machine", return_value="x86_64"),
              patch.object(installer, "_reviewed_orca_release", return_value=None),
              patch.object(installer, "discover_official_prusa_versions", return_value=[]),
              patch.object(installer, "_request", side_effect=upstream)):
            choices = [row for row in installer.release_catalogue() if row["engine"] == "orcaslicer"]
        self.assertEqual({row["version"]: row["prerelease"] for row in choices},
                         {"2.5.6": False, "2.6.0-beta1": True})
        self.assertTrue(all(row["bundle_sha256"] == "a" * 64 for row in choices))

    def test_future_orca_requires_exact_profile_source_before_download(self):
        version = "2.6.0-beta1"
        name = f"OrcaSlicer_Linux_AppImage_Ubuntu2404_V{version}.AppImage"
        release = {"engine": "orcaslicer", "version": version,
                   "bundle_url": f"https://github.com/OrcaSlicer/OrcaSlicer/releases/download/v{version}/{name}",
                   "bundle_sha256": "a" * 64, "binary_sha256": "a" * 64,
                   "asset_size": 200_000_000, "prerelease": True}
        with (TemporaryDirectory() as tmp,
              patch.object(installer, "STORE", Path(tmp)),
              patch.object(installer, "_write_operation") as operation,
              patch.object(installer, "_download") as download,
              patch.object(installer, "_request", side_effect=[
                  io.BytesIO(json.dumps({"object": {"type": "commit", "sha": "b" * 40}}).encode()),
                  io.BytesIO(b'{"machine_list": []}')])):
            installer._install("id", release)
            download.assert_not_called()
            self.assertEqual(operation.call_args.kwargs["status"], "failed")
            self.assertIn("profile source is incomplete", operation.call_args.kwargs["message"])

    def test_official_orca_255_install_rejects_wrong_identity_before_download(self):
        for rejected in ({"bundle_sha256": "0" * 64},
                         {"binary_sha256": "0" * 64},
                         {"asset_size": 42},
                         {"bundle_url": "https://github.com/gavrd7/MakerVault/releases/download/v2.5.5/Orca.AppImage"}):
            release = {"engine": "orcaslicer", "version": installer.ORCA_255_VERSION,
                       "bundle_sha256": installer.ORCA_255_SHA256,
                       "binary_sha256": installer.ORCA_255_SHA256,
                       "asset_size": installer.ORCA_255_SIZE,
                       "bundle_url": "https://github.com/OrcaSlicer/OrcaSlicer/releases/download/v2.5.5/" + installer.ORCA_255_ASSET,
                       **rejected}
            with self.subTest(rejected=rejected), patch.object(installer, "_download") as download, patch.object(installer, "_write_operation") as status:
                installer._install("invalid", release)
                download.assert_not_called()
                self.assertEqual(status.call_args.kwargs["status"], "failed")

    def test_rate_limit_fallback_keeps_available_bambu_and_orca_downloads(self):
        rows = installer._reviewed_rate_limit_fallback()
        bambu = {row["version"] for row in rows if row["engine"] == "bambustudio"}
        self.assertTrue({"02.09.01.70", "02.09.02.62"} <= bambu)
        self.assertNotIn("02.08.02.61", bambu)
        orca = {row["version"]: row for row in rows if row["engine"] == "orcaslicer"}
        self.assertIn("2.4.2", orca)
        self.assertIn("2.5.3", orca)
        self.assertEqual(orca["2.5.5"]["bundle_sha256"], installer.ORCA_255_SHA256)
        self.assertTrue(orca["2.5.5"]["bundle_url"].startswith("https://github.com/OrcaSlicer/OrcaSlicer/"))

    def test_reviewed_orca_253_requires_exact_makervault_release_identity(self):
        self._assert_reviewed_orca_identity("2.5.3")

    def test_reviewed_orca_254_requires_exact_makervault_release_identity(self):
        self._assert_reviewed_orca_identity("2.5.4")

    def test_orca_254_install_refuses_unreviewed_asset_before_download(self):
        sha = installer.REVIEWED_ORCA_254_SHA256
        release = {
            "engine": "orcaslicer", "version": "2.5.4", "source": "makervault-reviewed-release",
            "bundle_sha256": sha, "binary_sha256": sha,
            "bundle_url": "https://github.com/OrcaSlicer/OrcaSlicer/releases/download/v2.5.4/Orca.AppImage",
        }
        with (patch.object(installer, "_request") as request,
              patch.object(installer, "_write_operation") as status):
            installer._install("unreviewed", release)
        request.assert_not_called()
        self.assertEqual(status.call_args.kwargs["status"], "failed")
        self.assertIn("not approved", status.call_args.kwargs["message"])

    def _assert_reviewed_orca_identity(self, version):
        from io import BytesIO

        tag, filename, sha = installer.REVIEWED_ORCA_DOWNLOADS[version]
        url = "https://github.com/gavrd7/MakerVault/releases/download/" + tag + "/" + filename
        correct = {
            "tag_name": tag, "draft": False, "prerelease": False,
            "assets": [{
                "name": filename, "size": 180000000,
                "digest": "sha256:" + sha,
                "browser_download_url": url,
            }],
        }

        def run(release_info):
            installer.RELEASE_CACHE["items"] = []
            installer.RELEASE_CACHE["time"] = 0
            def fake_request(path, **_kwargs):
                if "/gavrd7/MakerVault/releases/tags/" in path:
                    return BytesIO(json.dumps(release_info).encode())
                return BytesIO(json.dumps([]).encode() if "/releases?per_page=" in path
                               else json.dumps({"assets": []}).encode())
            with patch.object(installer.platform, "machine", return_value="x86_64"), \
                 patch.object(installer, "_request", side_effect=fake_request):
                return [row for row in installer.release_catalogue()
                        if row["engine"] == "orcaslicer" and row["version"] == version]

        accepted = run(correct)
        self.assertEqual(len(accepted), 1)
        self.assertEqual(accepted[0]["bundle_sha256"], sha)
        self.assertEqual(accepted[0]["bundle_url"], url)
        self.assertEqual(accepted[0]["source"], "makervault-reviewed-release")
        for change in (
            {"draft": True},
            {"prerelease": True},
            {"tag_name": tag.replace("-mv1", "-mv0")},
            {"assets": [{**correct["assets"][0], "digest": "sha256:" + "0" * 64}]},
            {"assets": [{**correct["assets"][0], "browser_download_url":
                        f"https://github.com/OrcaSlicer/OrcaSlicer/releases/download/v{version}/" + filename}]},
        ):
            with self.subTest(change=change):
                self.assertEqual(run({**correct, **change}), [])

    def test_only_sha_verified_bundled_orca_250_is_offered_for_k2(self):
        from io import BytesIO
        from unittest.mock import patch as mock_patch

        def upstream(url, **kwargs):
            if url.endswith("/releases/tags/v2.4.2"):
                asset = "OrcaSlicer_Linux_AppImage_Ubuntu2404_V2.4.2.AppImage"
                return BytesIO(json.dumps({
                    "tag_name": "v2.4.2", "draft": False, "prerelease": False,
                    "assets": [{
                        "name": asset,
                        "digest": "sha256:" + installer.APPROVED_ORCA["2.4.2"],
                        "size": 180000000,
                        "browser_download_url":
                            "https://github.com/OrcaSlicer/OrcaSlicer/releases/download/v2.4.2/" + asset,
                    }],
                }).encode())
            return BytesIO(json.dumps(release()).encode())

        with TemporaryDirectory() as tmp:
            image = Path(tmp) / "orcaslicer.AppImage"
            image.write_bytes(b"reviewed fixture")
            appdir = Path(tmp) / "squashfs-root"
            appdir.mkdir()
            (appdir / "AppRun").write_text("verified fixture runtime")
            with mock_patch.object(installer, "REVIEWED_ORCA_SOURCE", image), \
                 mock_patch.object(installer, "REVIEWED_ORCA_APPDIR", appdir), \
                 mock_patch.object(installer, "_sha256", return_value=installer.REVIEWED_ORCA_SHA256), \
                 mock_patch.object(installer.platform, "machine", return_value="x86_64"), \
                 mock_patch.object(installer, "_request", side_effect=upstream):
                releases = installer.release_catalogue()
            orca = {row["version"]: row for row in releases if row["engine"] == "orcaslicer"}
            self.assertEqual(set(orca), {"2.4.2", "2.5.0"})
            self.assertEqual(orca["2.5.0"]["bundle_sha256"], installer.EXPECTED_ORCA_SHA)
            self.assertEqual(orca["2.5.0"]["source"], "bundled-reviewed-image")
            self.assertIsNone(orca["2.5.0"]["bundle_url"])
            self.assertNotEqual(orca["2.5.0"]["bundle_sha256"],
                                "d13eb0a9cd618ed080ab6b82c64c0a60c4501aac91e88d5ac2c3b526fb141a7c")

    def test_missing_or_tampered_bundled_orca_never_falls_back_to_upstream(self):
        from io import BytesIO
        with TemporaryDirectory() as tmp:
            image = Path(tmp) / "orcaslicer.AppImage"
            image.write_bytes(b"invalid")
            appdir = Path(tmp) / "squashfs-root"
            appdir.mkdir()
            (appdir / "AppRun").write_text("fixture")
            for variant in ("bad-hash", "missing-appimage", "symlink"):
                with self.subTest(variant=variant):
                    installer.RELEASE_CACHE["items"] = []
                    image.unlink(missing_ok=True)
                    if variant == "bad-hash":
                        image.write_bytes(b"stock upstream")
                    elif variant == "symlink":
                        image.symlink_to(appdir / "AppRun")
                    def upstream(url, **kwargs):
                        if "/releases/tags/v2.4.2" in url:
                            return BytesIO(json.dumps({"assets": []}).encode())
                        return BytesIO(json.dumps(release()).encode())
                    with patch.object(installer, "REVIEWED_ORCA_SOURCE", image), \
                         patch.object(installer, "REVIEWED_ORCA_APPDIR", appdir), \
                         patch.object(installer.platform, "machine", return_value="x86_64"), \
                         patch.object(installer, "_request", side_effect=upstream):
                        choices = installer.release_catalogue()
                    self.assertFalse(any(row["engine"] == "orcaslicer"
                                         and row["version"] == "2.5.0" for row in choices))

    def test_bundled_orca_cannot_download_stock_250(self):
        from inspect import getsource
        source = getsource(installer._install)
        self.assertIn('release.get("bundle_sha256") != REVIEWED_ORCA_SHA256', source)
        self.assertIn('_sha256(REVIEWED_ORCA_SOURCE) != REVIEWED_ORCA_SHA256', source)
        self.assertIn('_sha256(image) != REVIEWED_ORCA_SHA256', source)
        self.assertIn('shutil.copyfile(REVIEWED_ORCA_SOURCE, image)', source)
        self.assertIn('if bundled_orca:', source)

    def test_existing_verified_bambu_runtime_is_repaired_without_store_write_access(self):
        import stat
        from slicer_worker.engine_registry import BAMBU_RUNTIME_SHA256, BAMBU_VERSION
        with TemporaryDirectory() as temp:
            store = Path(temp)
            root = store / "versions" / "bambustudio" / BAMBU_VERSION / "squashfs-root"
            inner = root / "bin" / "bambu-studio"
            inner.parent.mkdir(parents=True)
            inner.write_bytes(b"fixture verified binary")
            inner.chmod(0o700)
            (root / "AppRun").write_text("#!/bin/sh\n")
            resources = root / "resources" / "profiles"
            resources.mkdir(parents=True)
            resources.chmod(0o700)
            resource = resources / "BBL.json"
            resource.write_text("{}")
            resource.chmod(0o600)
            usr_share = root / "usr" / "share"
            usr_share.mkdir(parents=True)
            usr_share.chmod(0o700)
            (store / "active.json").write_text("{}")
            manifest = {"engines": {"bambustudio": {
                "version": BAMBU_VERSION, "binary": str(root / "AppRun"),
                "binary_sha256": BAMBU_RUNTIME_SHA256,
            }}}
            with patch.object(installer, "STORE", store), \
                 patch.object(installer, "_manifest", return_value=manifest), \
                 patch.object(installer, "_sha256", return_value=BAMBU_RUNTIME_SHA256):
                installer.repair_active_bambu_runtime_permissions()
            for directory in (root, resources, usr_share):
                mode = stat.S_IMODE(directory.stat().st_mode)
                self.assertEqual(mode & 0o055, 0o055)
                self.assertEqual(mode & 0o022, 0)
            self.assertEqual(stat.S_IMODE(resource.stat().st_mode) & 0o044, 0o044)
            self.assertEqual(stat.S_IMODE(resource.stat().st_mode) & 0o022, 0)
            self.assertEqual(stat.S_IMODE(inner.stat().st_mode) & 0o111, 0o111)

    def test_bambu_repair_refuses_unverified_runtime(self):
        from slicer_worker.engine_registry import BAMBU_RUNTIME_SHA256, BAMBU_VERSION
        with TemporaryDirectory() as temp:
            store = Path(temp)
            root = store / "versions" / "bambustudio" / BAMBU_VERSION / "squashfs-root"
            inner = root / "bin" / "bambu-studio"
            inner.parent.mkdir(parents=True)
            inner.write_text("not the pinned runtime")
            (root / "AppRun").write_text("fixture")
            (store / "active.json").write_text("{}")
            manifest = {"engines": {"bambustudio": {
                "version": BAMBU_VERSION, "binary": str(root / "AppRun"),
                "binary_sha256": BAMBU_RUNTIME_SHA256,
            }}}
            with patch.object(installer, "STORE", store), \
                 patch.object(installer, "_manifest", return_value=manifest):
                with self.assertLogs(installer.LOGGER, level="WARNING") as captured:
                    installer.repair_active_bambu_runtime_permissions()
                self.assertIn("Skipping Bambu runtime permissions repair",
                              "\\n".join(captured.output))
                # Never grant access or change the active manifest if its
                # runtime has not passed the pinned binary identity check.
                self.assertEqual((store / "active.json").read_text(), "{}")

    def test_published_version_directory_is_worker_traversable(self):
        # mkdtemp starts at 0700; worker UID 10001 must be able to
        # traverse a version published by installer UID 10002.
        from inspect import getsource
        source = getsource(installer._install)
        self.assertIn("stage.chmod(0o755)\n        os.rename(stage, target)", source)

    def test_creality_cli_probe_uses_explicit_cli_switch(self):
        # Upstream requires --cli to avoid launching the wxWidgets GUI.
        from inspect import getsource
        source = getsource(installer._install)
        self.assertIn('str(app_run), "--cli", "--help"', source)

    def test_arbitrary_download_urls_and_commands_not_accepted(self):
        with self.assertRaises(ValueError):
            installer.start_install("../crealityprint", "7.3.1", "b" * 64)
        with self.assertRaises(ValueError):
            installer.start_install("crealityprint", "../7.3.1", "b" * 64)
        with self.assertRaises(ValueError):
            installer.start_install("crealityprint", "7.3.1", "https://example.com/")

    def test_incomplete_status_journal_fails_safely_on_restart(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "operations.json"
            with patch.object(installer, "OPERATION_FILE", path):
                with installer.LOCK:
                    installer.OPERATIONS.clear()
                    installer.OPERATIONS["e8dd1df5-e218-4db5-a254-03c3642f2772"] = {
                        "id": "e8dd1df5-e218-4db5-a254-03c3642f2772",
                        "engine": "crealityprint", "version": "7.3.1",
                        "status": "downloading", "progress": 32, "message": "Downloading",
                    }
                    installer._persist_operations()
                    installer.OPERATIONS.clear()
                installer._restore_operations()
                with installer.LOCK:
                    self.assertEqual(next(iter(installer.OPERATIONS.values()))["status"], "failed")
                    installer.OPERATIONS.clear()


    def test_new_bambu_release_is_discovered_without_changing_legacy_digest(self):
        from io import BytesIO
        newest = "02.10.00.01"
        def asset(version, digest, build):
            name = f"BambuStudio_ubu24-v{version}-{build}.AppImage"
            return {"name": name, "digest": "sha256:" + digest,
                    "size": 280000000,
                    "browser_download_url":
                    f"https://github.com/bambulab/BambuStudio/releases/download/v{version}/{name}"}
        releases = [
            {"tag_name": "v" + installer.BAMBU_VERSION, "draft": False,
             "prerelease": False, "assets": [asset(installer.BAMBU_VERSION,
                installer.BAMBU_APPIMAGE_SHA256, "20261103183404")]},
            {"tag_name": "v" + newest, "draft": False,
             "prerelease": False, "assets": [asset(newest, "c" * 64, "20261128123456")]},
            {"tag_name": "v02.10.00.02", "draft": True,
             "prerelease": False, "assets": [asset("02.10.00.02", "d" * 64, "20261128123456")]},
            {"tag_name": "v02.10.00.03", "draft": False,
             "prerelease": False, "assets": [asset("02.10.00.03", "", "20261128123456")]},
        ]
        def request(url, **kwargs):
            if "bambulab/BambuStudio" in url:
                return BytesIO(json.dumps(releases).encode())
            return BytesIO(b"[]")
        with patch.object(installer.platform, "machine", return_value="x86_64"), \
             patch.object(installer, "_request", side_effect=request):
            actual = [r for r in installer.release_catalogue()
                      if r["engine"] == "bambustudio"]
        self.assertEqual({r["version"] for r in actual},
                         {installer.BAMBU_VERSION, newest})
        self.assertEqual(next(r for r in actual if r["version"] == newest)["bundle_sha256"], "c" * 64)
        self.assertEqual(next(r for r in actual if r["version"] == installer.BAMBU_VERSION)["binary_sha256"],
                         installer.BAMBU_RUNTIME_SHA256)


class PrereleaseDiscoveryRegressionTests(unittest.TestCase):
    def test_bambu_publisher_beta_and_stable_ubuntu_asset_are_distinct(self):
        stable = "02.09.02.65"
        beta = "02.10.00.01"
        def row(version, prerelease):
            name = f"BambuStudio_ubuntu24.04-v{version}-20261208142859.AppImage"
            return {"tag_name":"v"+version,"draft":False,"prerelease":prerelease,
                "assets":[{"name":name,"size":188738040,"digest":"sha256:"+("a" if prerelease else "b")*64,
                    "browser_download_url":f"https://github.com/bambulab/BambuStudio/releases/download/v{version}/{name}"}]}
        def request(url, **kwargs):
            return io.BytesIO(json.dumps([row(stable,False),row(beta,True)] if "bambulab/BambuStudio" in url else []).encode())
        with patch.object(installer, "RELEASE_CACHE", {"time":0,"items":[]}), \
             patch.object(installer.platform,"machine",return_value="x86_64"), \
             patch.object(installer,"_request",side_effect=request), \
             patch.object(installer,"discover_official_prusa_versions",return_value=[]), \
             patch.object(installer,"discover_official_anycubic_versions",return_value=[]), \
             patch.object(installer,"discover_community_anycubic_candidates",return_value=[]):
            found = {r["version"]:r["prerelease"] for r in installer.release_catalogue() if r["engine"]=="bambustudio"}
        self.assertEqual(found,{stable:False,beta:True})

    def test_creality_latest_build_and_beta_are_deterministic(self):
        def asset(version, build, url_version=None):
            name = f"CrealityPrint-V{version}.{build}-x86_64-Release.AppImage"
            return {"name":name,"size":220000000,"digest":"sha256:"+str(build)[-1]*64,
                    "browser_download_url":f"https://github.com/CrealityOfficial/CrealityPrint/releases/download/v{url_version or version}/{name}"}
        releases = [
            {"tag_name":"v8.0.0","draft":False,"prerelease":False,"assets":[
                asset("8.0.0",7721),asset("8.0.0",7764),asset("8.0.0",7738),asset("8.0.0",9999,"9.0.0"),asset("9.0.0",9999)]},
            {"tag_name":"v7.3.4","draft":False,"prerelease":True,"assets":[asset("7.3.4",6469)]},
        ]
        with patch.object(installer, "RELEASE_CACHE", {"time":0,"items":[]}), \
             patch.object(installer.platform,"machine",return_value="x86_64"), \
             patch.object(installer,"SUPPORTED",{"crealityprint":"CrealityOfficial/CrealityPrint"}), \
             patch.object(installer,"_request",side_effect=lambda _:io.BytesIO(json.dumps(releases).encode())):
            rows=installer.release_catalogue()
        self.assertEqual([(r["version"],r["prerelease"]) for r in rows],[("8.0.0",False),("7.3.4",True)])
        self.assertTrue(rows[0]["bundle_url"].endswith("7764-x86_64-Release.AppImage"))
        self.assertEqual(rows[0]["build"],7764)

    def test_force_refresh_is_bounded_and_respects_backoff(self):
        with patch.object(installer,"RELEASE_CACHE",{"time":99,"items":[]}), \
             patch.object(installer,"CATALOGUE_REFRESHING",False), \
             patch.object(installer,"CATALOGUE_PARTIAL",[]), \
             patch.object(installer,"LAST_FORCED_REFRESH",0), \
             patch.object(installer,"FORCED_METADATA_AFTER",0), \
             patch.object(installer,"GITHUB_RETRY_AT",0), \
             patch.object(installer.time,"time",return_value=1000), \
             patch.object(installer.time,"monotonic",return_value=100), \
             patch.object(installer,"Thread") as thread:
            installer.catalogue_response(force=True)
            self.assertEqual(installer.FORCED_METADATA_AFTER,1000)
            thread.assert_called_once()
            installer.CATALOGUE_REFRESHING=False
            installer.RELEASE_CACHE["time"]=100
            installer.catalogue_response(force=True)
            thread.assert_called_once()
            installer.LAST_FORCED_REFRESH=0
            installer.GITHUB_RETRY_AT=1100
            installer.catalogue_response(force=True)
            thread.assert_called_once()

if __name__ == "__main__":
    unittest.main()

