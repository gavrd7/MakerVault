"""Anycubic vendor-native JSON remains safe at import and execution boundaries."""
import json
from django.test import SimpleTestCase

from core.slicer_profiles import _check_orca_json, SlicerProfileError


class AnycubicImportedScriptSafetyTests(SimpleTestCase):
    def test_inert_anycubic_native_defaults_are_preserved_as_candidates(self):
        data = json.dumps({
            "name": "Anycubic Kobra X 0.4 nozzle",
            "post_process": [], "post_process_scripts": "",
            "post_processing": None,
        })
        result = _check_orca_json(data, allow_inert_script_keys=True)
        self.assertEqual(result["name"], "Anycubic Kobra X 0.4 nozzle")
        with self.assertRaises(SlicerProfileError):
            _check_orca_json(data)

    def test_anycubic_import_never_admits_executable_commands(self):
        for forbidden in (
            "curl https://example.invalid", ["echo test"], [""]))
            :
            with self.subTest(forbidden=forbidden), self.assertRaises(SlicerProfileError):
                _check_orca_json(
                    json.dumps({"post_process": forbidden}),
                    allow_inert_script_keys=True)
