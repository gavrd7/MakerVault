"""Offline contract tests for published official Prusa Flatpak releases."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from slicer_worker.prusa_flatpak_distribution import (
    discover_official_prusa_versions, ensure_flathub, parse_official_prusa_release)


def info(**replacements):
    values = {
        "Ref": "app/com.prusa3d.PrusaSlicer/x86_64/stable",
        "Version": "2.9.7",
        "Commit": "22caa5995fef8170cbed1d404f993996e5552e47159391666a7b096a85d8f641",
        "Collection": "org.flathub.Stable",
    }
    values.update(replacements)
    return "\n".join(f"   {key}: {value}" for key, value in values.items())


class OfficialPrusaCatalogueTests(unittest.TestCase):
    def test_signed_official_amd64_stable_commit_is_selection_token(self):
        result = parse_official_prusa_release(info())
        self.assertEqual(result["engine"], "prusaslicer")
        self.assertEqual(result["version"], "2.9.7")
        self.assertIsNone(result["bundle_url"])
        self.assertEqual(result["source"], "official-flathub")
        self.assertEqual(result["bundle_sha256"],
                         "22caa5995fef8170cbed1d404f993996e5552e47159391666a7b096a85d8f641")

    def test_no_untrusted_platform_commit_or_ambiguous_version(self):
        for mutation in (
            {"Ref": "app/com.prusa3d.PrusaSlicer/aarch64/stable"},
            {"Ref": "app/com.prusa3d.PrusaSlicer/x86_64/beta"},
            {"Ref": "app/org.evil.PrusaSlicer/x86_64/stable"},
            {"Version": "2.9.7-rc1"},
            {"Version": "2.9.7;rm -rf /"},
            {"Commit": "0" * 63},
            {"Collection": "org.unknown"},
        ):
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                parse_official_prusa_release(info(**mutation))
        with self.assertRaises(ValueError):
            parse_official_prusa_release(info() + "\nVersion: 3.0.0")
        with self.assertRaises(ValueError):
            parse_official_prusa_release("")

    def test_signed_commit_history_offers_distinct_published_versions(self):
        current = parse_official_prusa_release(info())
        old_commit = "c" * 64
        old = parse_official_prusa_release(info(Version="2.9.6", Commit=old_commit))
        history = ("Commit: " + current["bundle_sha256"] + "\\n"
                   "Commit: " + old_commit + "\\n"
                   "Commit: " + old_commit + "\\n")
        with TemporaryDirectory() as temporary:
            with patch("slicer_worker.prusa_flatpak_distribution.discover_official_prusa",
                       return_value=current), patch(
                       "slicer_worker.prusa_flatpak_distribution.run_flatpak") as invoke:
                invoke.side_effect = [
                    history, info(Version="2.9.6", Commit=old_commit)]
                rows = discover_official_prusa_versions(Path(temporary))
        self.assertEqual([row["version"] for row in rows], ["2.9.7", "2.9.6"])
        self.assertEqual(rows[1]["bundle_sha256"], old_commit)
        self.assertEqual(invoke.call_count, 2)

    def test_missing_historical_commits_never_block_verified_current_version(self):
        current = parse_official_prusa_release(info())
        with TemporaryDirectory() as temporary:
            with patch("slicer_worker.prusa_flatpak_distribution.discover_official_prusa",
                       return_value=current), patch(
                       "slicer_worker.prusa_flatpak_distribution.run_flatpak",
                       side_effect=ValueError("pruned")):
                rows = discover_official_prusa_versions(Path(temporary))
        self.assertEqual(rows, [current])

    def test_existing_untrusted_flathub_remote_is_rejected(self):
        with TemporaryDirectory() as temporary:
            with patch("slicer_worker.prusa_flatpak_distribution.run_flatpak") as invoke:
                invoke.side_effect = ["", "flathub https://evil.example/repo/\n"]
                with self.assertRaisesRegex(ValueError, "origin or signature policy changed"):
                    ensure_flathub(Path(temporary))
                self.assertEqual(invoke.call_count, 2)

    def test_remote_without_gpg_validation_is_refused(self):
        with TemporaryDirectory() as temporary:
            with patch("slicer_worker.prusa_flatpak_distribution.run_flatpak") as invoke:
                invoke.side_effect = [
                    "", "flathub https://dl.flathub.org/repo/ no-gpg-verify\\n"]
                with self.assertRaisesRegex(ValueError, "signature policy changed"):
                    ensure_flathub(Path(temporary))

    def test_correct_official_flathub_url_is_admitted(self):
        with TemporaryDirectory() as temporary:
            with patch("slicer_worker.prusa_flatpak_distribution.run_flatpak") as invoke:
                invoke.side_effect = ["", "flathub https://dl.flathub.org/repo/\n"]
                ensure_flathub(Path(temporary))
                self.assertEqual(invoke.call_count, 2)


if __name__ == "__main__":
    unittest.main()
