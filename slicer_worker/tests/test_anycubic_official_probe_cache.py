"""Official native probe may reuse only HMAC-authenticated publisher identities."""
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
import urllib.error
from unittest.mock import patch

from scripts.probe_anycubic_official_linux import (
    acquire_verified_official_probe_deb, require_fresh_native_evidence,
    official_native_baseline_passes, PACKAGES_URL)
from slicer_worker.anycubic_official_distribution import (
    official_anycubic_releases, save_official_anycubic_release_snapshot)
from slicer_worker.tests.test_anycubic_official_distribution import stanza, _Response


TOKEN = "official-native-probe-installer-token-00000000000000"


class AnycubicOfficialProbeCacheTests(unittest.TestCase):
    @staticmethod
    def prepared(tmp):
        root = Path(tmp)
        raw = b"original-official-apt-deb"
        digest = hashlib.sha256(raw).hexdigest()
        index = stanza("2.0.0.7", digest=digest, size=len(raw))
        release = official_anycubic_releases(index)[0]
        snapshot = root / "official-anycubic-releases.json"
        save_official_anycubic_release_snapshot(
            [release], snapshot, secret=TOKEN, now=time.time())
        cache = root / "official-anycubic-cache"
        cache.mkdir()
        (cache / (digest + ".deb")).write_bytes(raw)
        return release, snapshot, cache, raw, index

    def test_both_vendor_endpoints_blocked_uses_original_authenticated_bytes(self):
        with TemporaryDirectory() as tmp:
            release, snapshot, cache, raw, _index = self.prepared(tmp)
            forbidden = urllib.error.HTTPError(
                PACKAGES_URL, 403, "Publisher CDN denied access", {}, None)
            with patch("scripts.probe_anycubic_official_linux.urllib.request.urlopen",
                       side_effect=forbidden), patch(
                     "scripts.probe_anycubic_official_linux.download_exact",
                     side_effect=forbidden):
                selected, source = acquire_verified_official_probe_deb(
                    Path(tmp), requested_sha256=release["bundle_sha256"],
                    snapshot=snapshot, cache_dir=cache, secret=TOKEN)
            self.assertEqual(selected, release)
            self.assertEqual(source.read_bytes(), raw)

    def test_forged_or_missing_provenance_never_runs_offline_binary(self):
        with TemporaryDirectory() as tmp:
            release, snapshot, cache, _raw, _index = self.prepared(tmp)
            forbidden = urllib.error.HTTPError(
                PACKAGES_URL, 403, "Publisher CDN denied access", {}, None)
            with patch("scripts.probe_anycubic_official_linux.urllib.request.urlopen",
                       side_effect=forbidden):
                for changes in (
                    {"snapshot": snapshot, "cache_dir": cache, "secret": "wrong" * 8},
                    {"snapshot": None, "cache_dir": cache, "secret": TOKEN},
                    {"snapshot": snapshot, "cache_dir": cache,
                     "secret": TOKEN, "requested_sha256": "f" * 64},
                ):
                    with self.subTest(changes=changes), self.assertRaises(ValueError):
                        acquire_verified_official_probe_deb(Path(tmp), **changes)
                    self.assertFalse((Path(tmp) / "official-anycubic.deb").exists())

    def test_stale_or_symlinked_native_evidence_cannot_be_replayed(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            require_fresh_native_evidence(root)
            for name in ("anycubic-native-feature-results.json",
                         "anycubic-native-effect-results.json",
                         "anycubic-native-extended-results.json"):
                evidence = root / name
                evidence.write_text('{"version":"2.0.0.7"}')
                with self.assertRaisesRegex(ValueError, "fresh"):
                    require_fresh_native_evidence(root)
                evidence.unlink()
                evidence.symlink_to(root / "missing-evidence.json")
                with self.assertRaisesRegex(ValueError, "fresh"):
                    require_fresh_native_evidence(root)
                evidence.unlink()
            require_fresh_native_evidence(root)

    def test_original_vendor_baseline_does_not_require_failed_negative_effect(self):
        subset = {"anycubic-kobra-x-3mf": True,
                  "anycubic-painted-negative-cutout": False,
                  "anycubic-combined-spatial-effects": False}
        self.assertTrue(official_native_baseline_passes(0, 0, 0, subset))
        for args in ((1, 0, 0, subset), (0, 1, 0, subset),
                     (0, 0, 1, subset), (0, 0, 0, {}),
                     (0, 0, 0, {"anycubic-kobra-x-3mf": False}),
                     (0, 0, 0, {"anycubic-kobra-x-3mf": "true"})):
            with self.subTest(args=args):
                self.assertFalse(official_native_baseline_passes(*args))

    def test_live_publisher_metadata_keeps_priority_over_cached_identity(self):
        with TemporaryDirectory() as tmp:
            release, snapshot, cache, raw, index = self.prepared(tmp)
            def downloaded(url, dest, count, digest):
                self.assertEqual(url, release["bundle_url"])
                self.assertEqual(count, len(raw))
                self.assertEqual(digest, release["bundle_sha256"])
                dest.write_bytes(raw)
            with patch("scripts.probe_anycubic_official_linux.urllib.request.urlopen",
                       return_value=_Response(index, PACKAGES_URL)), patch(
                     "scripts.probe_anycubic_official_linux.download_exact",
                     side_effect=downloaded):
                selected, source = acquire_verified_official_probe_deb(
                    Path(tmp), requested_sha256=release["bundle_sha256"],
                    snapshot=snapshot, cache_dir=cache, secret="incorrect-token")
            self.assertEqual(selected, release)
            self.assertEqual(source.read_bytes(), raw)
