"""Offline contract tests for checksum-addressed Anycubic package discovery."""
import unittest

from slicer_worker.anycubic_release_index import (
    AnycubicReleaseIndexError, parse_packages_index, validate_official_package_url,
)

FILENAME = "prod/pool/main/a/anycubicslicernext/AnycubicSlicerNext_linux-v2.0.0.6-20261030105113.deb"
SHA = "a" * 64


def record(**changes):
    fields = {
        "Package": "anycubicslicernext",
        "Version": "2.0.0.6",
        "Architecture": "amd64",
        "Filename": FILENAME,
        "SHA256": SHA,
        "Size": "120000000",
    }
    fields.update(changes)
    return ("\n".join(k + ": " + v for k, v in fields.items()) + "\n\n").encode()


class AnycubicReleaseIndexTests(unittest.TestCase):
    def test_official_checksum_identity_remains_unapproved(self):
        matches = parse_packages_index(record())
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["package_version"], "2.0.0.6")
        self.assertEqual(matches[0]["package_sha256"], SHA)
        self.assertFalse(matches[0]["runtime_approved"])
        self.assertEqual(matches[0]["download_url"],
                         "https://cdn-universe-slicer.anycubic.com/" + FILENAME)


    def test_apt_root_relative_filename(self):
        root_relative = FILENAME.removeprefix("prod/")
        result = parse_packages_index(record(Filename=root_relative))[0]
        self.assertEqual(result["filename"], root_relative)
        self.assertEqual(result["download_url"],
                         "https://cdn-universe-slicer.anycubic.com/" + FILENAME)

    def test_rejects_malicious_metadata(self):
        for overrides in (
            {"Filename": "../evil.deb"},
            {"Filename": "prod/pool/main/a/anycubicslicernext/x.deb?redirect=1"},
            {"SHA256": "0" * 63},
            {"Architecture": "arm64"},
            {"Size": "0"},
            {"Size": "-10"},
            {"Version": "../../bad"},
        ):
            with self.subTest(overrides=overrides), self.assertRaises(AnycubicReleaseIndexError):
                parse_packages_index(record(**overrides))

    def test_no_non_official_package_url(self):
        self.assertEqual(
            validate_official_package_url("https://cdn-universe-slicer.anycubic.com/" + FILENAME),
            "https://cdn-universe-slicer.anycubic.com/" + FILENAME)
        for value in (
            "http://cdn-universe-slicer.anycubic.com/" + FILENAME,
            "https://cdn-universe-slicer.anycubic.com.evil.com/" + FILENAME,
            "https://cdn-universe-slicer.anycubic.com/" + FILENAME + "?x=1",
            "https://cdn-universe-slicer.anycubic.com/../../escape.deb",
        ):
            with self.assertRaises(AnycubicReleaseIndexError):
                validate_official_package_url(value)


if __name__ == "__main__":
    unittest.main()
