"""Future official Orca release identities remain exact and fail closed."""
from django.test import SimpleTestCase
from unittest.mock import patch

from core.slicer_official_profiles import OfficialProfileError
from core.slicer_official_release_resolver import resolve_official_release


class FutureOrcaDiscoveryTests(SimpleTestCase):
    def test_future_orca_catalogues_resolve_exact_publisher_commit(self):
        from core.slicer_official_release_resolver import _discover_orca_release
        _discover_orca_release.cache_clear()
        self.addCleanup(_discover_orca_release.cache_clear)
        for version in ("2.5.6", "2.6.0-beta1"):
            with self.subTest(version=version):
                with patch("core.slicer_official_release_resolver._get_json", side_effect=[
                    ({"tag_name": "v" + version, "draft": False, "prerelease": "-" in version}, b""),
                    ({"object": {"type": "commit", "sha": "a" * 40}}, b""),
                    ({key: [{"name": "Example"}] for key in ("machine_list", "process_list", "filament_list")}, b"")
                ]) as get:
                    release = resolve_official_release("orcaslicer", version)
                    self.assertEqual(release.ref, "a" * 40)
                    self.assertEqual(resolve_official_release("orcaslicer", version), release)
                    self.assertEqual(get.call_count, 3)

    @patch("core.slicer_official_release_resolver._get_json")
    def test_old_unreviewed_orca_is_not_discovered(self, get):
        for version in ("2.5.2", "2.5.5-beta", "../2.6.0"):
            with self.assertRaises(OfficialProfileError):
                resolve_official_release("orcaslicer", version)
        get.assert_not_called()
