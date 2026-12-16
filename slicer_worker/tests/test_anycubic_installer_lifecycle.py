"""Managed Anycubic lifecycle is version-aware but never approves mirror assets."""
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import subprocess

from slicer_worker.engine_installer_service import (
    SUPPORTED, start_install, start_lifecycle, _install_official_anycubic,
    release_catalogue,
)


class AnycubicManagedInstallTests(TestCase):
    def setUp(self):
        source = patch("slicer_worker.engine_installer_service.discover_community_anycubic_candidates",
                       return_value=[])
        source.start()
        self.addCleanup(source.stop)

    def test_official_download_remains_unavailable_without_vendor_provenance(self):
        self.assertEqual(SUPPORTED["anycubicslicernext"],
                         "ANYCUBIC-3D/AnycubicSlicerNext")
        with patch("slicer_worker.engine_installer_service.catalogue_response",
                   return_value={"releases": []}):
            with self.assertRaisesRegex(ValueError, "not in the approved"):
                start_install("anycubicslicernext", "2.0.0.7", "a" * 64)
        with self.assertRaisesRegex(ValueError, "Unknown engine release"):
            start_install("anycubicslicernext", "2.0.0", "a" * 64)

    def test_manager_lists_official_candidates_and_reviewed_community_fallback(self):
        candidates = [
            {"engine": "anycubicslicernext", "version": "2.0.0.7",
             "source": "official-anycubic-apt", "bundle_sha256": "a" * 64},
            {"engine": "anycubicslicernext", "version": "2.0.0.8",
             "source": "official-anycubic-apt", "bundle_sha256": "b" * 64},
        ]
        with patch("slicer_worker.engine_installer_service.SUPPORTED",
                   {"anycubicslicernext": "ANYCUBIC-3D/AnycubicSlicerNext"}), patch(
                   "slicer_worker.engine_installer_service.RELEASE_CACHE",
                   {"time": 0.0, "items": []}), patch(
                   "slicer_worker.engine_installer_service.platform.machine",
                   return_value="x86_64"), patch(
                   "slicer_worker.engine_installer_service.discover_official_anycubic_versions",
                   return_value=candidates), patch(
                   "slicer_worker.engine_installer_service.discover_community_anycubic_candidates",
                   return_value=[]):
            self.assertEqual([v["version"] for v in release_catalogue()],
                             ["2.0.0.7", "2.0.0.8"])
        with patch("slicer_worker.engine_installer_service.SUPPORTED",
                   {"anycubicslicernext": "ANYCUBIC-3D/AnycubicSlicerNext"}), patch(
                   "slicer_worker.engine_installer_service.RELEASE_CACHE",
                   {"time": 0.0, "items": []}), patch(
                   "slicer_worker.engine_installer_service.platform.machine",
                   return_value="x86_64"), patch(
                   "slicer_worker.engine_installer_service.discover_official_anycubic_versions",
                   side_effect=OSError("vendor APT unavailable")), patch(
                   "slicer_worker.engine_installer_service.discover_community_anycubic_candidates",
                   return_value=[]):
            self.assertEqual(release_catalogue(), [])

    def test_recent_official_apt_snapshot_survives_catalogue_outage(self):
        from slicer_worker.anycubic_official_distribution import (
            official_anycubic_releases, save_official_anycubic_release_snapshot)
        from slicer_worker.tests.test_anycubic_official_distribution import stanza
        rows = official_anycubic_releases(stanza("2.0.0.7"))
        with TemporaryDirectory() as tmp:
            store = Path(tmp)
            snapshot = store / "official-anycubic-releases.json"
            with (
                patch("slicer_worker.engine_installer_service.TOKEN", "t" * 40),
                patch("slicer_worker.engine_installer_service.STORE", store),
                patch("slicer_worker.engine_installer_service.SUPPORTED",
                      {"anycubicslicernext": "ANYCUBIC-3D/AnycubicSlicerNext"}),
                patch("slicer_worker.engine_installer_service.RELEASE_CACHE",
                      {"time": 0.0, "items": []}),
                patch("slicer_worker.engine_installer_service.platform.machine",
                      return_value="x86_64"),
                patch("slicer_worker.engine_installer_service.discover_official_anycubic_versions",
                      return_value=rows),
            ):
                self.assertEqual(release_catalogue(), rows)
            self.assertTrue(snapshot.is_file())
            with (
                patch("slicer_worker.engine_installer_service.TOKEN", "t" * 40),
                patch("slicer_worker.engine_installer_service.STORE", store),
                patch("slicer_worker.engine_installer_service.SUPPORTED",
                      {"anycubicslicernext": "ANYCUBIC-3D/AnycubicSlicerNext"}),
                patch("slicer_worker.engine_installer_service.RELEASE_CACHE",
                      {"time": 0.0, "items": []}),
                patch("slicer_worker.engine_installer_service.platform.machine",
                      return_value="x86_64"),
                patch("slicer_worker.engine_installer_service.discover_official_anycubic_versions",
                      side_effect=OSError("publisher CDN 403")),
            ):
                self.assertEqual(release_catalogue(), rows)
            snapshot.unlink()
            with (
                patch("slicer_worker.engine_installer_service.TOKEN", "t" * 40),
                patch("slicer_worker.engine_installer_service.STORE", store),
                patch("slicer_worker.engine_installer_service.SUPPORTED",
                      {"anycubicslicernext": "ANYCUBIC-3D/AnycubicSlicerNext"}),
                patch("slicer_worker.engine_installer_service.RELEASE_CACHE",
                      {"time": 0.0, "items": []}),
                patch("slicer_worker.engine_installer_service.platform.machine",
                      return_value="x86_64"),
                patch("slicer_worker.engine_installer_service.discover_official_anycubic_versions",
                      side_effect=OSError("publisher CDN 403")),
            ):
                self.assertEqual(release_catalogue(), [])

    def test_installed_four_component_versions_use_existing_lifecycle(self):
        with patch("slicer_worker.engine_installer_service.installed_versions",
                   return_value={"anycubicslicernext": []}):
            with self.assertRaisesRegex(ValueError, "unavailable"):
                start_lifecycle("anycubicslicernext", "2.0.0.7", "activate")
            with self.assertRaisesRegex(ValueError, "Invalid installed"):
                start_lifecycle("anycubicslicernext", "../../etc", "activate")


class OfficialAnycubicVersionLifecycleTests(TestCase):
    def setUp(self):
        source = patch("slicer_worker.engine_installer_service.discover_community_anycubic_candidates",
                       return_value=[])
        source.start()
        self.addCleanup(source.stop)

    def release(self, version):
        return {
            "engine": "anycubicslicernext", "version": version,
            "bundle_sha256": "a" * 64,
            "bundle_url": "https://cdn-universe-slicer.anycubic.com/"
                          "prod/pool/main/a/anycubicslicernext/"
                          "AnycubicSlicerNext_linux-v" + version + "-20261126040754.deb",
            "asset_size": 100000000, "source": "official-anycubic-apt",
            "architecture": "linux/amd64", "package_version": "1:" + version,
        }

    def test_catalogue_versions_select_exact_sha_not_arbitrary_version(self):
        first, second = self.release("2.0.0.7"), self.release("2.0.0.8")
        second["bundle_sha256"] = "b" * 64
        with patch("slicer_worker.engine_installer_service.catalogue_response",
                   return_value={"releases": [first, second]}), patch(
                   "slicer_worker.engine_installer_service.Thread") as thread, patch(
                   "slicer_worker.engine_installer_service._persist_operations"), patch(
                   "slicer_worker.engine_installer_service.OPERATIONS", {}):
            op = start_install("anycubicslicernext", "2.0.0.8", "b" * 64)
            self.assertEqual(op["version"], "2.0.0.8")
            thread.return_value.start.assert_called_once()
        with patch("slicer_worker.engine_installer_service.catalogue_response",
                   return_value={"releases": [first, second]}), patch(
                   "slicer_worker.engine_installer_service.OPERATIONS", {}):
            with self.assertRaisesRegex(ValueError, "not in the approved"):
                start_install("anycubicslicernext", "2.0.0.8", "a" * 64)

    def test_separate_installed_versions_preserve_older_runtime(self):
        with TemporaryDirectory() as tmp:
            store = Path(tmp)
            (store / "versions/anycubicslicernext").mkdir(parents=True)
            operations = []
            current = {"schema_version": 1, "engines": {}}

            def downloaded(release, target, progress):
                target.write_bytes(b"official-package")
                progress(65)

            def stage(package, target, *, expected_sha256):
                target.mkdir()
                (target / "bin").mkdir()
                (target / "bin/AnycubicSlicerNext").write_bytes(b"\x7fELFvendor")
                (target / "AppRun").write_text("#!/bin/sh\nexit 0\n")
                (target / "AppRun").chmod(0o555)
                digest = hashlib.sha256((target / "AppRun").read_bytes()).hexdigest()
                return {"application_version": package_version[0],
                        "candidate_entrypoint_sha256": digest,
                        "binary_sha256": hashlib.sha256(b"\x7fELFvendor").hexdigest(),
                        "package_sha256": "a" * 64,
                        "package_version": "1:" + package_version[0]}

            def manifest_write(store_path, record):
                current.update(record)

            package_version = ["2.0.0.7"]
            with (
                patch("slicer_worker.engine_installer_service.TOKEN", "t" * 40),
                patch("slicer_worker.engine_installer_service.STORE", store),
                patch("slicer_worker.engine_installer_service._write_operation",
                      side_effect=lambda _, **kw: operations.append(kw)),
                patch("slicer_worker.engine_installer_service.download_official_anycubic_deb",
                      side_effect=downloaded),
                patch("slicer_worker.engine_installer_service.stage_verified_official_deb",
                      side_effect=stage),
                patch("slicer_worker.engine_installer_service.subprocess.run",
                      return_value=subprocess.CompletedProcess([], 0)),
                patch("slicer_worker.engine_installer_service.make_runtime_worker_readable"),
                patch("slicer_worker.engine_installer_service._manifest",
                      side_effect=lambda _: dict(current)),
                patch("slicer_worker.engine_installer_service._write",
                      side_effect=manifest_write),
                patch("slicer_worker.engine_installer_service.preserve_active_identities"),
            ):
                _install_official_anycubic("test-first", self.release("2.0.0.7"))
                self.assertEqual(operations[-1]["status"], "completed")
                first = store / "versions/anycubicslicernext/2.0.0.7"
                self.assertTrue((first / "runtime/AppRun").exists())
                from slicer_worker.engine_compatibility_qualification import (
                    read_qualification, FEATURES,
                )
                expected = hashlib.sha256((first / "runtime/AppRun").read_bytes()).hexdigest()
                proof = read_qualification(store, "anycubicslicernext", "2.0.0.7", expected)
                self.assertEqual(set(proof["features"]), set(FEATURES))
                self.assertEqual(proof["features"]["colour_painting"], "not_tested")
                package_version[0] = "2.0.0.8"
                _install_official_anycubic("test-second", self.release("2.0.0.8"))
                self.assertEqual(operations[-1]["status"], "completed")
                self.assertTrue((first / "runtime/AppRun").exists())
                self.assertTrue((store / "versions/anycubicslicernext/2.0.0.8/runtime/AppRun").exists())
                self.assertEqual(
                    current["engines"]["anycubicslicernext"]["version"],
                    "2.0.0.7")
                self.assertIn("prior engine remains active", operations[-1]["message"])
                second = store / "versions/anycubicslicernext/2.0.0.8"
                digest = hashlib.sha256((second / "runtime/AppRun").read_bytes()).hexdigest()
                self.assertIsNotNone(
                    read_qualification(store, "anycubicslicernext", "2.0.0.8", digest))
                self.assertIsNone(
                    read_qualification(store, "anycubicslicernext", "2.0.0.8", "f" * 64))

    def test_blocked_vendor_download_uses_only_exact_cached_package(self):
        """A CDN 403 may trigger SHA-verified cache, never a mirror URL."""
        import urllib.error
        from unittest.mock import Mock
        for cache_hit in (False, True):
            with self.subTest(cache_hit=cache_hit), TemporaryDirectory() as tmp:
                store = Path(tmp)
                (store / "versions/anycubicslicernext").mkdir(parents=True)
                events = []
                cache = Mock(return_value=cache_hit)
                inspect = Mock(side_effect=ValueError("stopped after verified cache"))
                with (
                    patch("slicer_worker.engine_installer_service.STORE", store),
                    patch("slicer_worker.engine_installer_service._write_operation",
                          side_effect=lambda _, **kw: events.append(kw)),
                    patch("slicer_worker.engine_installer_service.download_official_anycubic_deb",
                          side_effect=urllib.error.HTTPError(
                              "https://cdn-universe-slicer.anycubic.com", 403,
                              "publisher denied", {}, None)),
                    patch("slicer_worker.engine_installer_service.copy_verified_official_anycubic_cache",
                          cache),
                    patch("slicer_worker.engine_installer_service.stage_verified_official_deb",
                          inspect),
                ):
                    _install_official_anycubic("http-403", self.release("2.0.0.7"))
                cache.assert_called_once()
                self.assertEqual(
                    cache.call_args.args[0]["bundle_sha256"], "a" * 64)
                self.assertEqual(
                    cache.call_args.args[1],
                    store / "official-anycubic-cache")
                self.assertEqual(events[-1]["status"], "failed")
                self.assertFalse(
                    (store / "versions/anycubicslicernext/2.0.0.7").exists())
                self.assertEqual(inspect.call_count, 1 if cache_hit else 0)

    def test_official_cdn_failure_falls_back_only_to_reviewed_same_version(self):
        """A publisher 403 cannot select an unreviewed or downgraded build."""
        import urllib.error
        from slicer_worker.anycubic_community_policy import (
            REVIEWED_ARCHIVES, eligible_community_candidates,
        )
        from slicer_worker.anycubic_community_distribution import community_candidates

        def reviewed(version):
            provider = "MineTech13/anycubic-slicer-next"
            digest, size = REVIEWED_ARCHIVES[(provider, version)]
            tag = "v" + version
            filename = f"AnycubicSlicer-{version}-x86_64.AppImage"
            rows = community_candidates(provider, [{
                "tag_name": tag, "draft": False, "prerelease": False,
                "assets": [{"name": filename, "digest": "sha256:" + digest,
                            "size": size,
                            "browser_download_url":
                                f"https://github.com/{provider}/releases/download/{tag}/{filename}"}],
            }])
            self.assertEqual(len(rows), 1)
            return rows[0]

        with TemporaryDirectory() as tmp:
            store = Path(tmp)
            (store / "versions/anycubicslicernext").mkdir(parents=True)
            events = []
            with (
                patch("slicer_worker.engine_installer_service.STORE", store),
                patch("slicer_worker.engine_installer_service._write_operation",
                      side_effect=lambda _, **kw: events.append(kw)),
                patch("slicer_worker.engine_installer_service.download_official_anycubic_deb",
                      side_effect=urllib.error.HTTPError(
                          "https://cdn-universe-slicer.anycubic.com", 403,
                          "publisher unavailable", {}, None)),
                patch("slicer_worker.engine_installer_service.copy_verified_official_anycubic_cache",
                      return_value=False),
                patch("slicer_worker.engine_installer_service.discover_community_anycubic_candidates",
                      return_value=[reviewed("2.0.0.5"), reviewed("2.0.0.7")]),
                patch("slicer_worker.engine_installer_service._install_community_anycubic")
                      as alternate,
            ):
                _install_official_anycubic("fallback", self.release("2.0.0.7"))
                alternate.assert_called_once()
                selection = alternate.call_args.args[1]
                self.assertEqual(selection["version"], "2.0.0.7")
                self.assertTrue(selection["distribution_reviewed"])
                self.assertEqual(selection["source"], "community-anycubic-appimage")
                self.assertFalse(list((store / "versions/anycubicslicernext").glob(".stage-*")))
                alternate.reset_mock()
                _install_official_anycubic("unavailable", self.release("2.0.0.8"))
                alternate.assert_not_called()
                self.assertEqual(events[-1]["status"], "failed")
                self.assertFalse((store / "versions/anycubicslicernext/2.0.0.8").exists())

    def test_official_integrity_failure_must_not_select_community(self):
        """Publisher integrity errors must stop, rather than trigger a mirror."""
        with TemporaryDirectory() as tmp:
            store = Path(tmp)
            (store / "versions/anycubicslicernext").mkdir(parents=True)
            with (
                patch("slicer_worker.engine_installer_service.STORE", store),
                patch("slicer_worker.engine_installer_service._write_operation"),
                patch("slicer_worker.engine_installer_service.download_official_anycubic_deb",
                      side_effect=ValueError("publisher digest mismatch")),
                patch("slicer_worker.engine_installer_service._install_community_anycubic")
                      as community,
            ):
                _install_official_anycubic("tamper", self.release("2.0.0.7"))
                community.assert_not_called()

    def test_official_deb_control_mismatch_never_publishes_version(self):
        for changed in ("package_version", "package_sha256"):
            with self.subTest(changed=changed), TemporaryDirectory() as tmp:
                store = Path(tmp)
                (store / "versions/anycubicslicernext").mkdir(parents=True)
                events = []
                def downloaded(release, target, progress):
                    target.write_bytes(b"official-package")
                def staged(package, target, *, expected_sha256):
                    return {
                        "application_version": "2.0.0.7",
                        "package_version": "1:2.0.0.7",
                        "package_sha256": "a" * 64,
                    } | ({changed: "1:2.0.0.6" if changed == "package_version"
                          else "b" * 64})
                with (
                    patch("slicer_worker.engine_installer_service.STORE", store),
                    patch("slicer_worker.engine_installer_service._write_operation",
                          side_effect=lambda _, **kw: events.append(kw)),
                    patch("slicer_worker.engine_installer_service.download_official_anycubic_deb",
                          side_effect=downloaded),
                    patch("slicer_worker.engine_installer_service.stage_verified_official_deb",
                          side_effect=staged),
                ):
                    _install_official_anycubic("changed-control", self.release("2.0.0.7"))
                self.assertEqual(events[-1]["status"], "failed")
                self.assertFalse((store / "versions/anycubicslicernext/2.0.0.7").exists())

    def test_native_version_mismatch_never_activates_or_overwrites(self):
        with TemporaryDirectory() as tmp:
            store = Path(tmp)
            (store / "versions/anycubicslicernext").mkdir(parents=True)
            events = []
            def downloaded(release, target, progress):
                target.write_bytes(b"official-package")
            def staged(package, target, *, expected_sha256):
                return {"application_version": "2.0.0.6"}
            with (
                patch("slicer_worker.engine_installer_service.TOKEN", "t" * 40),
                patch("slicer_worker.engine_installer_service.STORE", store),
                patch("slicer_worker.engine_installer_service._write_operation",
                      side_effect=lambda _, **kw: events.append(kw)),
                patch("slicer_worker.engine_installer_service.download_official_anycubic_deb",
                      side_effect=downloaded),
                patch("slicer_worker.engine_installer_service.stage_verified_official_deb",
                      side_effect=staged),
            ):
                _install_official_anycubic("mismatch", self.release("2.0.0.7"))
            self.assertEqual(events[-1]["status"], "failed")
            self.assertFalse((store / "versions/anycubicslicernext/2.0.0.7").exists())
