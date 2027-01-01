"""Known Creality 8.0 tagged source mismatch must never appear as exact."""
import unittest
from unittest.mock import patch

from core.slicer_official_profiles import OfficialProfileError
from core.slicer_official_release_resolver import resolve_official_release


class Creality8ProfileProvenanceTests(unittest.TestCase):
    @patch("core.slicer_official_release_resolver._get_json")
    def test_known_mismatch_fails_before_network(self, get_json):
        with self.assertRaisesRegex(OfficialProfileError, "do not match the verified Linux build"):
            resolve_official_release("crealityprint", "8.0.0")
        get_json.assert_not_called()

    @patch("core.slicer_official_release_resolver._discover_release")
    def test_known_mismatch_does_not_change_existing_release_resolution(self, discover):
        self.assertEqual(resolve_official_release("crealityprint", "7.3.1").ref, "v7.3.1")
        discover.assert_not_called()
        discover.return_value = ("CrealityOfficial/CrealityPrint", "a" * 40)
        self.assertEqual(resolve_official_release("crealityprint", "7.3.3").ref, "a" * 40)
        discover.assert_called_once_with("crealityprint", "7.3.3")
