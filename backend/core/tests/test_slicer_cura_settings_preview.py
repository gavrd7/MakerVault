"""Literal-only Cura stack previews cannot execute inherited formulas."""
from unittest import TestCase
from core.slicer_cura_settings_preview import preview_literal_settings
from core.slicer_cura_definitions import CuraDefinitionError


class CuraLiteralSettingsTests(TestCase):
    def setUp(self):
        self.definitions = {
            "base": (
                b'{"version":2,"name":"Base","settings":{"machine":{"type":"category",'
                b'"children":{"layer_height":{"type":"float","default_value":0.2},'
                b'"wall_line_count":{"type":"int","default_value":2},'
                b'"support_enable":{"type":"bool","default_value":false},'
                b'"speed_print":{"type":"float","default_value":"layer_height * 100"}}}}}'
            ),
            "child": (
                b'{"version":2,"name":"Child","inherits":"base",'
                b'"overrides":{"layer_height":{"value":"0.16"},'
                b'"wall_line_count":{"value":"1 + 2"},'
                b'"support_enable":{"value":"True"}}}'
            ),
        }

    def test_literals_inherit_but_formulas_remain_unresolved(self):
        result = preview_literal_settings(
            "child", self.definitions,
            ["layer_height", "wall_line_count", "support_enable", "speed_print"],
        )
        self.assertEqual(result.settings, {"layer_height": 0.16, "support_enable": True})
        self.assertEqual(result.unresolved, ("speed_print", "wall_line_count"))

    def test_selected_quality_can_override_matched_printer(self):
        quality = {
            "definition": "child", "type": "quality", "name": "Draft",
            "values": {"wall_line_count": "3", "layer_height": "0.28"},
        }
        result = preview_literal_settings(
            "child", self.definitions, ["layer_height", "wall_line_count"], quality=quality
        )
        self.assertEqual(result.settings, {"layer_height": 0.28, "wall_line_count": 3})
        self.assertEqual(result.quality, "Draft")

    def test_unrelated_printer_quality_fails_closed(self):
        with self.assertRaises(CuraDefinitionError):
            preview_literal_settings(
                "child", self.definitions, ["layer_height"],
                quality={"definition": "other", "type": "quality", "values": {}},
            )

    def test_nonnumeric_expression_never_evaluated(self):
        malicious = {
            "definition": "child", "type": "quality", "name": "Unsafe",
            "values": {"layer_height": "__import__('os').system('touch /tmp/evil')"},
        }
        result = preview_literal_settings(
            "child", self.definitions, ["layer_height"], quality=malicious
        )
        self.assertEqual(result.settings, {})
        self.assertEqual(result.unresolved, ("layer_height",))

    def test_missing_parent_and_invalid_keys_rejected(self):
        with self.assertRaises(CuraDefinitionError):
            preview_literal_settings("child", {"child": self.definitions["child"]}, ["layer_height"])
        with self.assertRaises(CuraDefinitionError):
            preview_literal_settings("child", self.definitions, ["../layer_height"])

    def test_explicit_machine_quality_family_supplies_literal_overrides(self):
        definitions = {
            **self.definitions,
            "child": (
                b'{"version":2,"name":"Child","inherits":"base",'
                b'"metadata":{"quality_definition":"base"}}'
            ),
        }
        result = preview_literal_settings(
            "child", definitions, ["layer_height", "wall_line_count"],
            quality={
                "definition": "base", "type": "quality", "name": "Family quality",
                "values": {"layer_height": "0.18", "wall_line_count": "3"},
            },
        )
        self.assertEqual(result.settings, {"layer_height": 0.18, "wall_line_count": 3})

    def test_parent_quality_rejected_without_declared_family(self):
        with self.assertRaises(CuraDefinitionError):
            preview_literal_settings(
                "child", self.definitions, ["layer_height"],
                quality={"definition": "base", "type": "quality",
                         "values": {"layer_height": "0.28"}},
            )

    def test_unrelated_family_rejected_even_when_declared(self):
        definitions = {
            **self.definitions,
            "child": (
                b'{"version":2,"name":"Child","inherits":"base",'
                b'"metadata":{"quality_definition":"unrelated"}}'
            ),
        }
        with self.assertRaises(CuraDefinitionError):
            preview_literal_settings(
                "child", definitions, ["layer_height"],
                quality={"definition": "unrelated", "type": "quality",
                         "values": {"layer_height": "0.28"}},
            )


    def test_inherited_value_is_not_erased_by_child_default(self):
        definitions = {
            "base": b'{"version":2,"name":"B","settings":{"speed_print":'
                    b'{"type":"float","default_value":50,"value":"layer_height * 100"}}}',
            "child": b'{"version":2,"name":"C","inherits":"base","overrides":'
                     b'{"speed_print":{"default_value":60}}}',
        }
        result = preview_literal_settings("child", definitions, ["speed_print"])
        self.assertEqual(result.settings, {})
        self.assertEqual(result.unresolved, ("speed_print",))

    def test_inherited_override_properties_merge_before_application(self):
        definitions = {
            "base": b'{"version":2,"name":"B","settings":{"speed_print":'
                    b'{"type":"float","default_value":50}},'
                    b'"overrides":{"speed_print":{"value":40}}}',
            "child": b'{"version":2,"name":"C","inherits":"base","settings":'
                     b'{"speed_print":{"default_value":60}},"overrides":'
                     b'{"speed_print":{"default_value":70}}}',
        }
        result = preview_literal_settings("child", definitions, ["speed_print"])
        self.assertEqual(result.settings, {"speed_print": 40.0})

    def test_partial_child_setting_preserves_type_and_updates_default(self):
        definitions = {
            "base": b'{"version":2,"name":"B","settings":{"speed_print":'
                    b'{"type":"float","default_value":50}}}',
            "child": b'{"version":2,"name":"C","inherits":"base","settings":'
                     b'{"speed_print":{"default_value":60}}}',
        }
        result = preview_literal_settings("child", definitions, ["speed_print"])
        self.assertEqual(result.settings, {"speed_print": 60.0})

    def test_oversized_numeric_quality_token_remains_unresolved(self):
        quality = {"definition": "child", "type": "quality",
                   "values": {"wall_line_count": "9" * 5000}}
        result = preview_literal_settings("child", self.definitions,
                                          ["wall_line_count"], quality=quality)
        self.assertEqual(result.unresolved, ("wall_line_count",))

    def test_boolean_quality_tokens_allow_surrounding_whitespace(self):
        quality = {"definition": "child", "type": "quality",
                   "values": {"support_enable": "  FALSE  "}}
        result = preview_literal_settings("child", self.definitions,
                                          ["support_enable"], quality=quality)
        self.assertEqual(result.settings, {"support_enable": False})

    def test_oversized_native_integer_remains_unresolved(self):
        import json
        definitions = {"base": json.dumps({"version": 2, "name": "Base",
            "settings": {"wall_line_count": {"type": "int",
                         "default_value": 10 ** 200}}}).encode()}
        result = preview_literal_settings("base", definitions, ["wall_line_count"])
        self.assertEqual(result.settings, {})
        self.assertEqual(result.unresolved, ("wall_line_count",))
