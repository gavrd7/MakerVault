"""Offline contract tests for checksum-addressed Anycubic package discovery."""
import unittest

from slicer_worker.anycubic_release_index import (
    AnycubicReleaseIndexError, parse_packages_index, validate_official_package_url,
    select_official_package,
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

    def test_duplicate_index_entries_must_have_one_immutable_identity(self):
        # The vendor index may contain both /prod-relative and root-relative
        # descriptions of the exact same package. Do not show it twice.
        self.assertEqual(len(parse_packages_index(record() + record())), 1)
        self.assertEqual(len(parse_packages_index(
            record() + record(Filename=FILENAME.removeprefix("prod/")))), 1)
        for conflicting in (
            {"SHA256": "b" * 64},
            {"Size": "120000001"},
            {"Version": "2.0.0.7"},
        ):
            with self.subTest(conflicting=conflicting), self.assertRaises(
                    AnycubicReleaseIndexError):
                parse_packages_index(record() + record(**conflicting))
        # Distinct immutable filenames are valid side-by-side releases.
        other = FILENAME.replace("v2.0.0.6", "v2.0.0.7")
        self.assertEqual(len(parse_packages_index(
            record() + record(Filename=other, Version="2.0.0.7"))), 2)

    def test_selects_one_immutable_package_without_guessing_latest(self):
        second = FILENAME.replace("v2.0.0.6", "v2.0.0.7")
        entries = parse_packages_index(record() + record(
            Filename=second, Version="2.0.0.7", SHA256="b" * 64))
        with self.assertRaisesRegex(AnycubicReleaseIndexError, "multiple releases"):
            select_official_package(entries)
        self.assertEqual(
            select_official_package(entries, package_sha256="B" * 64)["package_sha256"],
            "b" * 64)
        for bad in (None, "c" * 64, "not-a-sha", "a" * 63):
            with self.subTest(bad=bad), self.assertRaises(AnycubicReleaseIndexError):
                select_official_package(entries, package_sha256=bad)
        self.assertEqual(select_official_package(entries[:1])["package_sha256"], SHA)
        with self.assertRaises(AnycubicReleaseIndexError):
            select_official_package([])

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
