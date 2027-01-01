"""Official profile catalogues follow the exact selected native engine release."""
from django.test import SimpleTestCase
from unittest.mock import patch

from core.slicer_official_profiles import OfficialProfileError
from core.slicer_official_release_resolver import (
    approved_catalogue_versions, default_catalogue_version,
    resolve_official_release,
)


class ExactOfficialCatalogueReleaseTests(SimpleTestCase):
    def test_every_supported_engine_has_exact_source_and_approved_release(self):
        expected = {
            "orcaslicer": {
                "2.4.2": ("OrcaSlicer/OrcaSlicer", "v2.4.2"),
                "2.5.0": ("OrcaSlicer/OrcaSlicer", "v2.5.0"),
                "2.5.3": ("OrcaSlicer/OrcaSlicer", "40c05129f566f3aef354ef4f9a6b3761fc678365"),
                "2.5.4": ("OrcaSlicer/OrcaSlicer", "74449c731fb5ebcbb13dd950aa2016feef83a76c"),
                "2.5.5": ("OrcaSlicer/OrcaSlicer", "3c88cf761ea11187b6b7fb48b2e0dd85ddf8a49a"),
            },
            "crealityprint": {
                "7.3.1": ("CrealityOfficial/CrealityPrint", "v7.3.1"),
                "7.3.2": ("CrealityOfficial/CrealityPrint", "6262848e302b8c0d593f2b341cd01310aa2f58a1"),
            },
            "bambustudio": {
                "02.08.02.61": ("bambulab/BambuStudio", "926a7192574bcb9b3a732e1ec59a46d79cb45466"),
                "02.09.02.62": ("bambulab/BambuStudio", "23a33758933e712c6041e1f8f135f7d6b50004aa"),
                "02.09.01.70": ("bambulab/BambuStudio", "v02.09.01.70"),
            },
            "prusaslicer": {
                "2.9.7": ("prusa3d/PrusaSlicer", "version_2.9.7"),
            },
            "snapmakerorca": {
                "2.4.0": ("Snapmaker/OrcaSlicer", "b1831e5dcb464172de33783142425aafda834fbc"),
                "2.4.1": ("Snapmaker/OrcaSlicer", "v2.4.1"),
            },
            "elegooslicer": {
                "1.5.3.4": ("elegooofficial/ElegooSlicer", "06333543f6298edd7783ccf75b7507949b1797ab"),
                "1.5.3.5": ("elegooofficial/ElegooSlicer", "v1.5.3.5"),
            },
        }
        for engine, releases in expected.items():
            self.assertEqual(approved_catalogue_versions(engine), tuple(releases))
            for version, (source, ref) in releases.items():
                with self.subTest(engine=engine, version=version):
                    result = resolve_official_release(engine, version)
                    self.assertEqual((result.engine, result.version,
                                      result.source, result.ref),
                                     (engine, version, source, ref))

    @patch('core.slicer_official_release_resolver._get_json', side_effect=OfficialProfileError('No approved official source'))
    def test_unknown_or_cross_engine_version_cannot_fall_back(self, get):
        for engine, version in (
                ("crealityprint", "7.3.0"),
                ("crealityprint", "2.5.0"),
                ("orcaslicer", "7.3.1"),
                ("orcaslicer", "2.6.0"),
                ("bambustudio", "2.9.6"),
                ("prusaslicer", "02.09.01.70"),
                ("snapmakerorca", "2.5.0"),
                ("unsupported", "7.3.1"),
                ("crealityprint", "../7.3.1")):
            with self.subTest(engine=engine, version=version):
                with self.assertRaises(OfficialProfileError):
                    resolve_official_release(engine, version)
        self.assertEqual(approved_catalogue_versions("unsupported"), ())

    def test_unselected_release_defaults_only_to_reviewed_version(self):
        self.assertEqual(default_catalogue_version("crealityprint"), "7.3.1")
        self.assertEqual(default_catalogue_version("bambustudio"), "02.09.01.70")
        self.assertEqual(default_catalogue_version("prusaslicer"), "2.9.7")
        self.assertEqual(default_catalogue_version("snapmakerorca"), "2.4.1")
        self.assertEqual(default_catalogue_version("orcaslicer"), "2.4.2")
        self.assertEqual(default_catalogue_version("elegooslicer"), "1.5.3.5")
        with self.assertRaises(OfficialProfileError):
            default_catalogue_version("unknown")

    def test_provider_constants_match_shared_reviewed_mapping(self):
        from core import (
            slicer_creality_official_profiles as cre,
            slicer_bambu_official_profiles as bbl,
            slicer_prusa_official_profiles as prusa,
            slicer_snapmaker_official_profiles as snap,
        )
        for p in (cre, bbl, prusa, snap):
            with self.subTest(engine=p.ENGINE):
                source = resolve_official_release(p.ENGINE, p.ENGINE_VERSION)
                self.assertEqual((p.SOURCE, p.REF), (source.source, source.ref))

    def test_dynamic_catalogue_is_pinned_and_cached(self):
        from core.slicer_official_release_resolver import _discover_release
        _discover_release.cache_clear()
        self.addCleanup(_discover_release.cache_clear)
        sha = "a" * 40
        for engine, version in (("crealityprint", "7.4.1"), ("bambustudio", "02.10.00.01")):
            with self.subTest(engine=engine):
                with patch("core.slicer_official_release_resolver._get_json", side_effect=[
                    ({"tag_name": "v" + version, "draft": False, "prerelease": False}, b""),
                    ({"object": {"type": "commit", "sha": sha}}, b""),
                    ({key: [{"name": "Example", "sub_path": "example.json"}]
                      for key in ("machine_list", "process_list", "filament_list")}, b""),
                ]) as get:
                    release = resolve_official_release(engine, version)
                    self.assertEqual(release.ref, sha)
                    self.assertEqual(resolve_official_release(engine, version), release)
                    self.assertEqual(get.call_count, 3)
                    self.assertIn("/" + sha + "/resources/profiles/", get.call_args.args[0])

    def test_incomplete_dynamic_catalogue_rejected(self):
        from core.slicer_official_release_resolver import _discover_release
        _discover_release.cache_clear()
        self.addCleanup(_discover_release.cache_clear)
        with patch("core.slicer_official_release_resolver._get_json", side_effect=[
            ({"tag_name": "v7.4.1", "draft": False, "prerelease": False}, b""),
            ({"object": {"type": "commit", "sha": "b" * 40}}, b""),
            ({"machine_list": []}, b""),
        ]):
            with self.assertRaises(OfficialProfileError):
                resolve_official_release("crealityprint", "7.4.1")


    def test_future_prusa_catalogue_source_uses_immutable_commit(self):
        from unittest.mock import patch
        from core.slicer_official_release_resolver import _discover_prusa_release
        _discover_prusa_release.cache_clear()
        self.addCleanup(_discover_prusa_release.cache_clear)
        commit = "a" * 40
        with patch("core.slicer_official_release_resolver._get_json", side_effect=[
            ({"tag_name": "version_2.9.8", "draft": False, "prerelease": False}, b""),
            ({"object": {"type": "tag", "sha": "b" * 40}}, b""),
            ({"object": {"type": "commit", "sha": commit}}, b""),
        ]) as get:
            identity = resolve_official_release("prusaslicer", "2.9.8")
            self.assertEqual((identity.source, identity.ref),
                             ("prusa3d/PrusaSlicer", commit))
            self.assertEqual(resolve_official_release("prusaslicer", "2.9.8"), identity)
            self.assertEqual(get.call_count, 3)
        with self.assertRaises(OfficialProfileError):
            resolve_official_release("prusaslicer", "../2.9.8")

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
