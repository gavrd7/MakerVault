"""Official vendor APT discovery, immutable version mapping and download checks."""
import io
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from slicer_worker.anycubic_official_distribution import (
    INDEX_URL, _open_exact, official_anycubic_releases,
    discover_official_anycubic_versions, download_official_anycubic_deb,
    copy_verified_official_anycubic_cache,
)
from slicer_worker.anycubic_release_index import AnycubicReleaseIndexError


def stanza(version, *, digest="a" * 64, filename=None, deb_version=None, size=120000000):
    filename = filename or ("pool/main/a/anycubicslicernext/"
                            "AnycubicSlicerNext_linux-v" + version + "-20261126040754.deb")
    return ("Package: anycubicslicernext\n"
            "Version: " + (deb_version or "1:" + version) + "\n"
            "Architecture: amd64\nFilename: " + filename + "\n"
            "SHA256: " + digest + "\nSize: " + str(size) + "\n\n").encode()


class _Response(io.BytesIO):
    def __init__(self, data, url):
        super().__init__(data)
        self.url = url

    def geturl(self):
        return self.url


class AnycubicOfficialDistributionTests(TestCase):
    def test_multiple_official_versions_distinct_from_deb_versions(self):
        results = official_anycubic_releases(
            stanza("2.0.0.5", deb_version="2.0.06") +
            stanza("2.0.0.7", digest="b" * 64, deb_version="1:2.0.0.7"))
        self.assertEqual([r["version"] for r in results], ["2.0.0.7", "2.0.0.5"])
        self.assertEqual(results[1]["package_version"], "2.0.06")
        self.assertEqual(results[0]["source"], "official-anycubic-apt")
        self.assertTrue(all(r["bundle_url"].startswith(
            "https://cdn-universe-slicer.anycubic.com/") for r in results))

    def test_unknown_filename_fails_closed_and_conflicting_same_app_version_rejected(self):
        self.assertEqual(official_anycubic_releases(stanza(
            "2.0.0.7", filename="pool/main/a/anycubicslicernext/something.deb")), [])
        with self.assertRaisesRegex(AnycubicReleaseIndexError, "Conflicting"):
            official_anycubic_releases(
                stanza("2.0.0.7") +
                stanza("2.0.0.7", digest="b" * 64,
                       filename="pool/main/a/anycubicslicernext/"
                                "AnycubicSlicerNext_linux-v2.0.0.7-20261127040754.deb"))

    def test_discovery_refuses_index_redirects(self):
        with patch("slicer_worker.anycubic_official_distribution._open_exact",
                   return_value=_Response(stanza("2.0.0.7"), INDEX_URL)):
            self.assertEqual(discover_official_anycubic_versions()[0]["version"], "2.0.0.7")
        with patch("slicer_worker.anycubic_official_distribution._open_exact",
                   return_value=_Response(stanza("2.0.0.7"), "https://mirror.invalid/Packages")):
            with self.assertRaises(AnycubicReleaseIndexError):
                discover_official_anycubic_versions()

    def test_verifies_exact_official_download_and_destroys_invalid_files(self):
        import hashlib
        raw = b"vendor-package-fixture"
        digest = hashlib.sha256(raw).hexdigest()
        release = official_anycubic_releases(stanza(
            "2.0.0.7", digest=digest, size=len(raw)))[0]
        with TemporaryDirectory() as tmp:
            target = Path(tmp) / "package.deb"
            with patch("slicer_worker.anycubic_official_distribution._open_exact",
                       return_value=_Response(raw, release["bundle_url"])):
                download_official_anycubic_deb(release, target, lambda _: None)
            self.assertEqual(target.read_bytes(), raw)
            target.unlink()
            with patch("slicer_worker.anycubic_official_distribution._open_exact",
                       return_value=_Response(b"tampered-package", release["bundle_url"])):
                with self.assertRaises(AnycubicReleaseIndexError):
                    download_official_anycubic_deb(release, target, lambda _: None)
            self.assertFalse(target.exists())

    def test_download_rejects_nonofficial_or_redirected_source(self):
        release = official_anycubic_releases(stanza("2.0.0.7"))[0]
        with TemporaryDirectory() as tmp:
            target = Path(tmp) / "package.deb"
            with self.assertRaises(AnycubicReleaseIndexError):
                download_official_anycubic_deb(
                    {**release, "bundle_url": "https://unofficial.example/package.deb"},
                    target, lambda _: None)
            with patch("slicer_worker.anycubic_official_distribution._open_exact",
                       return_value=_Response(b"fake", "https://mirror.example/redirect")):
                with self.assertRaises(AnycubicReleaseIndexError):
                    download_official_anycubic_deb(release, target, lambda _: None)
            self.assertFalse(target.exists())

    def test_official_digest_scoped_cache_recovers_cdn_403_without_third_party(self):
        import hashlib
        raw = b"exact-anycubic-original-deb"
        digest = hashlib.sha256(raw).hexdigest()
        release = official_anycubic_releases(stanza(
            "2.0.0.7", digest=digest, size=len(raw)))[0]
        with TemporaryDirectory() as tmp:
            folder = Path(tmp) / "official-anycubic-cache"
            output = Path(tmp) / "downloaded.deb"
            self.assertFalse(copy_verified_official_anycubic_cache(
                release, folder, output, lambda _: None))
            self.assertFalse(output.exists())
            folder.mkdir()
            cached = folder / (digest + ".deb")
            cached.write_bytes(raw)
            self.assertTrue(copy_verified_official_anycubic_cache(
                release, folder, output, lambda _: None))
            self.assertEqual(output.read_bytes(), raw)
            output.unlink()
            cached.write_bytes(b"tampered" + raw)
            with self.assertRaises(AnycubicReleaseIndexError):
                copy_verified_official_anycubic_cache(
                    release, folder, output, lambda _: None)
            self.assertFalse(output.exists())
            cached.unlink()
            cached.symlink_to(Path(tmp) / "untrusted.deb")
            with self.assertRaises(AnycubicReleaseIndexError):
                copy_verified_official_anycubic_cache(
                    release, folder, output, lambda _: None)
            cached.unlink()
            cached.write_bytes(raw)
            with self.assertRaises(AnycubicReleaseIndexError):
                copy_verified_official_anycubic_cache(
                    {**release, "bundle_url": "https://unofficial.invalid/fake.deb"},
                    folder, output, lambda _: None)
            self.assertFalse(output.exists())
