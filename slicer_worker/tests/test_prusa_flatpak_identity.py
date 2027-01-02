"""Offline tests for official Prusa Flatpak metadata admission."""
import unittest

from slicer_worker.prusa_flatpak_identity import (
    APP_REF, COLLECTION, ORIGIN, PrusaFlatpakIdentityError,
    parse_official_prusa_info,
)

COMMIT = "22caa5995fef8170cbed1d404f993996e5552e47159391666a7b096a85d8f641"


def info(**change):
    row = {
        "Ref": APP_REF,
        "Version": "2.9.7",
        "Origin": ORIGIN,
        "Collection": COLLECTION,
        "Commit": COMMIT,
    }
    row.update(change)
    return "\n".join(f"{key}: {value}" for key, value in row.items())


class OfficialPrusaFlatpakIdentityTests(unittest.TestCase):
    def test_accepts_only_official_stable_amd64_identity(self):
        result = parse_official_prusa_info(info())
        self.assertEqual(result.version, "2.9.7")
        self.assertEqual(result.ostree_commit, COMMIT)
        self.assertEqual(result.ref, APP_REF)
        self.assertEqual(result.remote, "flathub")

    def test_installed_historical_commit_uses_signed_subject_not_current_version(self):
        self.assertEqual(parse_official_prusa_info(info(
            Version="2.9.8", Subject="Release 2.9.7 (abcdef123456)")).version, "2.9.7")

    def test_rejects_nonofficial_and_ambiguous_metadata(self):
        for mutation in (
            {"Ref": "app/com.prusa3d.PrusaSlicer/aarch64/stable"},
            {"Ref": "app/com.prusa3d.PrusaSlicer/x86_64/beta"},
            {"Ref": "runtime/com.prusa3d.PrusaSlicer/x86_64/stable"},
            {"Origin": "untrusted"},
            {"Collection": "org.untrusted"},
            {"Commit": "0" * 63},
            {"Commit": "G" * 64},
            {"Version": "2.9.7-beta"},
            {"Version": "2.9.7; touch /tmp/evil"},
        ):
            with self.subTest(mutation=mutation), self.assertRaises(PrusaFlatpakIdentityError):
                parse_official_prusa_info(info(**mutation))
        with self.assertRaises(PrusaFlatpakIdentityError):
            parse_official_prusa_info(info() + "\nOrigin: flathub")
        with self.assertRaises(PrusaFlatpakIdentityError):
            parse_official_prusa_info("Version: 2.9.7")
        with self.assertRaises(PrusaFlatpakIdentityError):
            parse_official_prusa_info("")
        with self.assertRaises(PrusaFlatpakIdentityError):
            parse_official_prusa_info(info() + " " * 20_000)


if __name__ == "__main__":
    unittest.main()
