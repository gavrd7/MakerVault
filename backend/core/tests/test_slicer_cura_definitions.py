"""Focused security and inheritance tests for the first Cura integration slice."""
from django.test import SimpleTestCase

from core.slicer_cura_definitions import (
    CuraDefinitionError, parse_machine_definition, resolve_machine_definition,
    machine_artwork_names,
)


class CuraDefinitionTests(SimpleTestCase):
    def test_inherited_machine_artwork_and_metadata(self):
        definitions = {
            "fdmprinter": b'{"version":2,"name":"Base","metadata":{"visible":false,"platform_texture":"base.png"}}',
            "test_printer": b'{"version":2,"name":"Test printer","inherits":"fdmprinter","metadata":{"visible":true,"platform":"test.obj"}}',
        }
        result = resolve_machine_definition("test_printer", definitions)
        self.assertEqual(result["name"], "Test printer")
        self.assertEqual(result["metadata"]["visible"], True)
        self.assertEqual(machine_artwork_names(result),
                         {"platform": "test.obj", "platform_texture": "base.png"})

    def test_cycle_rejected(self):
        definitions = {
            "a": b'{"version":2,"name":"A","inherits":"b"}',
            "b": b'{"version":2,"name":"B","inherits":"a"}',
        }
        with self.assertRaises(CuraDefinitionError):
            resolve_machine_definition("a", definitions)

    def test_untrusted_parent_rejected(self):
        with self.assertRaises(CuraDefinitionError):
            parse_machine_definition(b'{"version":2,"name":"Bad","inherits":"../private"}')

    def test_untrusted_artwork_rejected(self):
        for name in ("../secret.png", "https://evil.test/a.png", "dir/plate.png", "model.svg"):
            with self.subTest(name=name), self.assertRaises(CuraDefinitionError):
                machine_artwork_names({"metadata": {"platform_texture": name}})

    def test_no_expression_evaluation(self):
        source = b'{"version":2,"name":"Safe","overrides":{"speed":{"value":"__import__(\\"os\\").system(\\"false\\")"}}}'
        self.assertIn("overrides", parse_machine_definition(source))

    def test_oversize_and_bad_format_rejected(self):
        with self.assertRaises(CuraDefinitionError):
            parse_machine_definition(b"x" * (1024 * 1024 + 1))
        with self.assertRaises(CuraDefinitionError):
            parse_machine_definition(b'{"version":1,"name":"Old"}')

    def test_official_spaced_3mf_and_uppercase_stl_platform_names(self):
        for filename in ("Atom 3 bed.3mf", "SH65_platform.STL",
                         "FelixPro2_platform.obj"):
            with self.subTest(filename=filename):
                result = machine_artwork_names({"metadata": {"platform": filename}})
                self.assertEqual(result["platform"], filename)

    def test_artwork_basename_still_rejects_traversal(self):
        for filename in ("../Atom 3 bed.3mf", "folder/bed.3mf",
                         "https://example.com/bed.3mf", "evil\\\\bed.3mf"):
            with self.subTest(filename=filename), self.assertRaises(CuraDefinitionError):
                machine_artwork_names({"metadata": {"platform": filename}})

    def test_duplicate_native_setting_keys_are_rejected(self):
        with self.assertRaises(CuraDefinitionError):
            parse_machine_definition(
                b'{"version":2,"name":"Machine",'
                b'"metadata":{"visible":true,"visible":false}}'
            )

    def test_nonfinite_native_json_values_are_rejected(self):
        for token in (b"NaN", b"Infinity", b"-Infinity"):
            with self.subTest(token=token), self.assertRaises(CuraDefinitionError):
                parse_machine_definition(
                    b'{"version":2,"name":"Machine","overrides":{"speed_print":{"value":'
                    + token + b'}}}'
                )
