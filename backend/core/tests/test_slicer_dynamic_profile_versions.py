"""Exact-version native profile-source discovery; stock Orca remains reviewed-only."""
from unittest.mock import patch

from django.test import SimpleTestCase

from core import slicer_official_release_resolver as releases
from core import slicer_snapmaker_official_profiles as snap
from core import slicer_elegoo_official_profiles as elegoo
from core.slicer_official_profiles import OfficialProfileError


class DynamicUpstreamProfileVersionTests(SimpleTestCase):
    def tearDown(self):
        releases._discover_release.cache_clear()
        snap._manifest.cache_clear()
        elegoo._manifest.cache_clear()

    def test_release_source_uses_immutable_commit_not_other_version(self):
        sha = "b" * 40
        cases = [
            ("snapmakerorca", "2.4.4", "Snapmaker/OrcaSlicer", "Snapmaker"),
            ("elegooslicer", "1.5.3.6", "elegooofficial/ElegooSlicer", "Elegoo"),
        ]
        for engine, version, repository, vendor in cases:
            with self.subTest(engine=engine):
                releases._discover_release.cache_clear()
                tag = "v" + version
                visited = []

                def upstream(url, maximum):
                    visited.append(url)
                    if url.endswith("/releases/tags/" + tag):
                        return {"tag_name": tag, "draft": False, "prerelease": False}, b""
                    if url.endswith("/git/ref/tags/" + tag):
                        return {"object": {"type": "commit", "sha": sha}}, b""
                    if url.endswith("/resources/profiles/" + vendor + ".json"):
                        return {
                            "machine_list": [{"name": "machine", "sub_path": "machine/test.json"}],
                            "process_list": [{"name": "process", "sub_path": "process/test.json"}],
                            "filament_list": [{"name": "filament", "sub_path": "filament/test.json"}],
                        }, b""
                    raise AssertionError("Unexpected upstream URL " + url)

                with patch.object(releases, "_get_json", side_effect=upstream):
                    resolved = releases.resolve_official_release(engine, version)
                self.assertEqual(resolved.source, repository)
                self.assertEqual(resolved.ref, sha)
                self.assertTrue(any("/" + sha + "/resources/profiles/" in url
                                    for url in visited))

    def test_explicit_prereleases_keep_exact_tag_and_commit(self):
        # Creality uses a numeric tag marked prerelease; other providers can
        # include an explicit beta/rc suffix. Neither changes the default.
        for engine, version in (("crealityprint", "7.3.4"), ("elegooslicer", "1.5.3.6-beta1")):
            with self.subTest(engine=engine):
                releases._discover_release.cache_clear()
                tag = "v" + version
                sha = "a" * 40
                with patch.object(releases, "_get_json", side_effect=[
                    ({"tag_name": tag, "draft": False, "prerelease": True}, b""),
                    ({"object": {"type": "commit", "sha": sha}}, b""),
                    ({key: [{"name": "Example", "sub_path": "example.json"}]
                      for key in ("machine_list", "process_list", "filament_list")}, b""),
                ]) as get:
                    resolved = releases.resolve_official_release(engine, version)
                self.assertEqual(resolved.ref, sha)
                self.assertTrue(get.call_args_list[0].args[0].endswith("/" + tag))
                self.assertTrue(get.call_args_list[1].args[0].endswith("/" + tag))
                self.assertNotEqual(releases.default_catalogue_version(engine), version)

    def test_beta_requires_exact_published_identity(self):
        for changes in ({"tag_name": "v1.5.3.6"}, {"prerelease": False}, {"draft": True}):
            with self.subTest(changes=changes):
                releases._discover_release.cache_clear()
                release = {"tag_name": "v1.5.3.6-beta1", "draft": False, "prerelease": True}
                release.update(changes)
                with patch.object(releases, "_get_json", return_value=(release, b"")) as get:
                    with self.assertRaises(OfficialProfileError):
                        releases.resolve_official_release("elegooslicer", "1.5.3.6-beta1")
                    self.assertEqual(get.call_count, 1)
        for version in ("1.5.3.6-beta1/../latest", "1.5.3.6-nightly", "1.5.3.6-beta1?x=1"):
            with patch.object(releases, "_get_json") as get:
                with self.assertRaises(OfficialProfileError):
                    releases.resolve_official_release("elegooslicer", version)
                get.assert_not_called()

    def test_reviewed_elegoo_release_does_not_require_live_github(self):
        with patch.object(releases, "_get_json", side_effect=OfficialProfileError("Rate limited")) as get:
            resolved = releases.resolve_official_release("elegooslicer", "1.5.3.4")
            self.assertEqual(resolved.ref, "06333543f6298edd7783ccf75b7507949b1797ab")
            get.assert_not_called()

    def test_orca_253_uses_reviewed_exact_upstream_profile_source(self):
        resolved = releases.resolve_official_release("orcaslicer", "2.5.3")
        self.assertEqual(resolved.source, "OrcaSlicer/OrcaSlicer")
        self.assertEqual(resolved.ref, "40c05129f566f3aef354ef4f9a6b3761fc678365")
        with self.assertRaises(OfficialProfileError):
            releases.resolve_official_release("orcaslicer", "2.5.2")

    def test_rejects_draft_version_not_pinned_to_stable_source(self):
        releases._discover_release.cache_clear()
        with patch.object(releases, "_get_json", return_value=(
            {"tag_name": "v1.5.3.6", "draft": True, "prerelease": False}, b"",
        )):
            with self.assertRaises(OfficialProfileError):
                releases.resolve_official_release("elegooslicer", "1.5.3.6")

    def test_snapmaker_and_elegoo_manifest_uses_selected_release(self):
        sha = "c" * 40
        for provider, engine, vendor, version in (
            (snap, "snapmakerorca", "Snapmaker", "2.4.4"),
            (elegoo, "elegooslicer", "Elegoo", "1.5.3.4"),
        ):
            with self.subTest(engine=engine):
                provider._manifest.cache_clear()
                expected = {
                    "name": vendor, "machine_list": [], "filament_list": [],
                    "process_list": [],
                }
                release = releases.CatalogueRelease(
                    engine, version, provider.SOURCE, sha)
                with patch.object(provider, "resolve_official_release", return_value=release), patch.object(
                    provider, "_get_json", return_value=(expected, b"")
                ) as request:
                    self.assertEqual(provider._manifest(vendor, version), expected)
                self.assertIn("/" + sha + "/resources/profiles/" + vendor + ".json",
                              request.call_args.args[0])
                provider._manifest.cache_clear()
