"""Literal-only Cura stack previews cannot execute inherited formulas."""
from django.test import SimpleTestCase
from core.slicer_cura_settings_preview import preview_literal_settings
from core.slicer_cura_definitions import CuraDefinitionError


class CuraLiteralSettingsTests(SimpleTestCase):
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
