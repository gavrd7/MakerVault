from unittest.mock import patch

from django.test import SimpleTestCase

from core.slicer_snapmaker_official_profiles import (
    _manifest, _entries, official_catalogue_models,
    search_snapmaker_profiles, fetch_snapmaker_profile, known_incompatible_filament,
)
from core.slicer_official_profiles import OfficialProfileError


class SnapmakerOfficialProfilesTests(SimpleTestCase):
    def tearDown(self):
        _manifest.cache_clear()

    @patch("core.slicer_snapmaker_official_profiles._get_json")
    def test_uses_manifest_for_search_and_profile_import(self, fetch):
        fetch.side_effect = [
            ({"name": "Snapmaker", "machine_list": [
                {"name": "Snapmaker U1 0.4 nozzle",
                 "sub_path": "machine/Snapmaker U1 0.4 nozzle.json"},
                {"name": "Unsafe", "sub_path": "machine/../bad.json"},
            ], "process_list": [], "filament_list": []}, b""),
            ({"type": "machine", "name": "Snapmaker U1 0.4 nozzle"},
             b'{"type":"machine","name":"Snapmaker U1 0.4 nozzle"}'),
        ]
        results = search_snapmaker_profiles("U1", "printer")
        self.assertEqual(len(results["profiles"]), 1)
        path = results["profiles"][0]["sub_path"]
        raw = fetch_snapmaker_profile("printer", "Snapmaker U1 0.4 nozzle", path)
        self.assertIn(b"Snapmaker U1", raw)
        self.assertEqual(fetch.call_count, 2)

    @patch("core.slicer_snapmaker_official_profiles._get_json")
    def test_unknown_source_or_subpath_rejected(self, fetch):
        fetch.return_value = ({"name": "Snapmaker", "machine_list": [], "process_list": [], "filament_list": []}, b"")
        with self.assertRaises(OfficialProfileError):
            fetch_snapmaker_profile("printer", "User Invented", "machine/User Invented.json")
        with self.assertRaises(OfficialProfileError):
            search_snapmaker_profiles("U1", "unknown")

    @patch("core.slicer_snapmaker_official_profiles._entries")
    def test_k1_search_excludes_known_incompatible_generic_pla_only(self, entries):
        generic = "Creality Generic PLA @K1-all"
        matte = "Creality Generic PLA Matte @K1-all"
        entries.return_value = [(name, "filament/" + name + ".json") for name in (generic, matte)]
        result = search_snapmaker_profiles("Generic PLA", "filament", "Creality", "Creality K1")
        self.assertEqual([row["name"] for row in result["profiles"]], [matte])
        self.assertEqual(result["total_matches"], 1)
        for machine in ("Creality K1C 0.4 nozzle", "Creality K1 SE", None):
            self.assertFalse(known_incompatible_filament(
                "Creality", "2.4.1", machine, generic, "filament/" + generic + ".json"))
        unfiltered = search_snapmaker_profiles("Generic PLA", "filament", "Creality")
        self.assertEqual(unfiltered["total_matches"], 2)

    @patch("core.slicer_snapmaker_official_profiles._get_json")
    def test_243_uses_exact_separate_vendor_profile_revision(self, fetch):
        from core.slicer_snapmaker_official_profiles import (
            BUNDLED_243_PROFILE_REF, snapmaker_profile_source,
        )
        name = "Snapmaker PLA Basic @U1 0.4 nozzle"
        path = "filament/" + name + ".json"
        fetch.side_effect = [
            ({"name": "Snapmaker", "machine_list": [], "process_list": [],
              "filament_list": [{"name": name, "sub_path": path}]}, b""),
            ({"type": "filament", "name": name}, b"fixture"),
        ]
        result = search_snapmaker_profiles("PLA Basic", "filament", version="2.4.3")
        self.assertEqual(result["source"], "Snapmaker/snapmaker-profiles")
        self.assertEqual(result["ref"], BUNDLED_243_PROFILE_REF)
        self.assertEqual(fetch_snapmaker_profile("filament", name, path, version="2.4.3"), b"fixture")
        for call in fetch.call_args_list:
            self.assertIn("/Snapmaker/snapmaker-profiles/" + BUNDLED_243_PROFILE_REF + "/", call.args[0])
            self.assertNotIn("resources/profiles", call.args[0])
        self.assertEqual(snapmaker_profile_source("Creality", "2.4.3")[:2],
                         ("Snapmaker/OrcaSlicer", "4e2cec3ab81a332c18b27d05e69ddbc63438189a"))
        self.assertEqual(snapmaker_profile_source("Snapmaker", "2.4.1")[:2],
                         ("Snapmaker/OrcaSlicer", "v2.4.1"))

    def test_242_and_beta_profiles_resolve_immutable_publisher_sources(self):
        from core.slicer_snapmaker_official_profiles import snapmaker_profile_source
        for version, revision in (
            ("2.4.2", "bcc264bdac86110bfe9a87b2bb5c65a1b5186177"),
            ("2.5.0-beta", "1d1a3745a901408c9e816f9618bb1b169e247de6"),
        ):
            with self.subTest(version=version):
                self.assertEqual(
                    snapmaker_profile_source("Snapmaker", version),
                    ("Snapmaker/snapmaker-profiles", revision,
                     f"https://raw.githubusercontent.com/Snapmaker/snapmaker-profiles/{revision}"),
                )
        self.assertEqual(snapmaker_profile_source("Creality", "2.5.0-beta")[:2],
                         ("Snapmaker/OrcaSlicer", "4f3c591d20b0ebb14640f67fcf2ce134facfd18f"))
