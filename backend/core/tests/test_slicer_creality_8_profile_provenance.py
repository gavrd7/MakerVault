"""Known Creality 8.0 tagged source mismatch must never appear as exact."""
import unittest
from unittest.mock import patch

from core.slicer_official_profiles import OfficialProfileError
from core.slicer_official_release_resolver import resolve_official_release


class Creality8ProfileProvenanceTests(unittest.TestCase):
    @patch("core.slicer_creality_installed_profiles.installed_vendors", side_effect=OfficialProfileError("Verified installed source unavailable"))
    @patch("core.slicer_official_release_resolver._get_json")
    def test_known_mismatch_fails_before_network(self, get_json, vendors):
        with self.assertRaisesRegex(OfficialProfileError, "installed source unavailable"):
            resolve_official_release("crealityprint", "8.0.0")
        get_json.assert_not_called()

    @patch("core.slicer_official_release_resolver._discover_release")
    def test_known_mismatch_does_not_change_existing_release_resolution(self, discover):
        self.assertEqual(resolve_official_release("crealityprint", "7.3.1").ref, "v7.3.1")
        discover.assert_not_called()
        discover.return_value = ("CrealityOfficial/CrealityPrint", "a" * 40)
        self.assertEqual(resolve_official_release("crealityprint", "7.3.3").ref, "a" * 40)
        discover.assert_called_once_with("crealityprint", "7.3.3")

    @patch("core.slicer_official_release_resolver._get_json")
    @patch("core.slicer_creality_installed_profiles.installed_vendors", return_value=["Creality"])
    @patch("core.slicer_creality_installed_profiles.installed_manifest")
    @patch("core.slicer_creality_installed_profiles.installed_preset")
    def test_normal_search_and_chain_use_only_installed_source(self, preset, manifest, vendors, get_json):
        import json
        from core.slicer_creality_official_profiles import search_creality_profiles
        from core.slicer_official_chain import official_profile_chain
        name, parent = "Creality K2 0.4 nozzle", "fdm_machine_common"
        paths = {name: "machine/k2.json", parent: "machine/base.json"}
        manifest.return_value = {"machine_list": [{"name": n, "sub_path": p} for n, p in paths.items()]}
        def read(kind, n, path, vendor):
            obj = {"name": n, "type": "machine"}
            if n == name:
                obj["inherits"] = parent
            return obj, json.dumps(obj).encode()
        preset.side_effect = read
        found = search_creality_profiles("K2", "printer", version="8.0.0")
        self.assertEqual(found["ref"], "installed-8.0.0.7764")
        self.assertEqual(found["profiles"], [{"name": name, "sub_path": paths[name]}])
        chain = official_profile_chain("crealityprint", "printer", name, paths[name], version="8.0.0")
        self.assertEqual([row[0] for row in chain], [parent, name])
        get_json.assert_not_called()
