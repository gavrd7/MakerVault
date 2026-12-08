"""Offline Cura material profile suggestions with exact maker/hotend selectors."""
from django.test import SimpleTestCase

from core.slicer_cura_definitions import CuraDefinitionError
from core.slicer_cura_material_settings import inspect_cura_material_settings


MATERIAL = b"""<?xml version="1.0"?>
<fdmmaterial xmlns="http://www.ultimaker.com/material" version="1.3">
 <metadata><GUID>material-test-guid</GUID></metadata>
 <properties><density>1.24</density><diameter>2.85</diameter></properties>
 <settings>
  <setting key="print temperature">200</setting>
  <setting key="heated bed temperature">60</setting>
  <machine>
   <machine_identifier manufacturer="Ultimaker B.V." product="Ultimaker S5"/>
   <setting key="heated bed temperature">55</setting>
   <hotend id="AA 0.4">
    <setting key="print temperature">210</setting>
   </hotend>
  </machine>
 </settings>
</fdmmaterial>
"""


class CuraMaterialSettingsTests(SimpleTestCase):
    def test_generic_properties_never_become_auto_approved_preset(self):
        result = inspect_cura_material_settings(MATERIAL)
        self.assertEqual(result.status, "preview_only")
        self.assertFalse(result.exact_machine_match)
        self.assertEqual(result.generic_values["material_diameter"], 2.85)
        self.assertEqual(result.generic_values["material_print_temperature"], 200)
        self.assertEqual(result.machine_values, {})

    def test_exact_machine_and_hotend_values_are_isolated(self):
        result = inspect_cura_material_settings(
            MATERIAL, manufacturer="Ultimaker B.V.",
            product="Ultimaker S5", hotend="AA 0.4",
        )
        self.assertTrue(result.exact_machine_match)
        self.assertEqual(result.machine_values, {
            "material_bed_temperature": 55,
            "material_print_temperature": 210,
        })

    def test_other_manufacturers_do_not_receive_vendor_specific_settings(self):
        result = inspect_cura_material_settings(
            MATERIAL, manufacturer="Creality",
            product="K2", hotend="AA 0.4",
        )
        self.assertFalse(result.exact_machine_match)
        self.assertEqual(result.machine_values, {})

    def test_ambiguous_and_partial_identity_fails_closed(self):
        with self.assertRaises(CuraDefinitionError):
            inspect_cura_material_settings(
                MATERIAL, manufacturer="Ultimaker B.V.",
            )
        with self.assertRaises(CuraDefinitionError):
            inspect_cura_material_settings(
                MATERIAL.replace(
                    b'<machine_identifier manufacturer="Ultimaker B.V." product="Ultimaker S5"/>',
                    b'<machine_identifier manufacturer="Ultimaker B.V." product="Ultimaker S5"/>'
                    b'<machine_identifier manufacturer="Ultimaker B.V." product="Ultimaker S5"/>'
                ) .replace(b'</machine>', b'</machine><machine>'
                            b'<machine_identifier manufacturer="Ultimaker B.V." product="Ultimaker S5"/>'
                            b'</machine>'),
                manufacturer="Ultimaker B.V.", product="Ultimaker S5",
            )

    def test_nonliteral_material_temperature_rejected(self):
        malformed = MATERIAL.replace(
            b'<setting key="print temperature">200</setting>',
            b'<setting key="print temperature">__import__("os")</setting>',
        )
        with self.assertRaises(CuraDefinitionError):
            inspect_cura_material_settings(malformed)

    def test_xml_external_entity_rejected(self):
        payload = MATERIAL.replace(
            b'<?xml version="1.0"?>',
            b'<!DOCTYPE fdmmaterial [<!ENTITY x SYSTEM "file:///etc/passwd">]>',
        )
        with self.assertRaises(CuraDefinitionError):
            inspect_cura_material_settings(payload)

    def test_hotend_match_is_distinct_from_machine_match(self):
        for hotend, expected in (("AA 0.4", True), ("BB 0.8", False), (None, False)):
            with self.subTest(hotend=hotend):
                result = inspect_cura_material_settings(
                    MATERIAL, manufacturer="Ultimaker B.V.",
                    product="Ultimaker S5", hotend=hotend,
                )
                self.assertTrue(result.exact_machine_match)
                self.assertEqual(result.exact_hotend_match, expected)
                if not expected:
                    self.assertNotIn("material_print_temperature", result.machine_values)

    def test_hotend_without_machine_is_rejected(self):
        with self.assertRaises(CuraDefinitionError):
            inspect_cura_material_settings(MATERIAL, hotend="AA 0.4")

    def test_oversized_material_numeric_token_rejected(self):
        with self.assertRaises(CuraDefinitionError):
            inspect_cura_material_settings(MATERIAL.replace(b">200<", b">" + b"0" * 200 + b"<"))

    def test_duplicate_material_sections_and_properties_are_rejected(self):
        for original, duplicate in (
            (b"</metadata>", b"</metadata><metadata><GUID>other</GUID></metadata>"),
            (b"</metadata>", b"<GUID>other</GUID></metadata>"),
            (b"</properties>", b"<diameter>1.75</diameter></properties>"),
            (b"</properties>", b"</properties><properties/>"),
            (b"</settings>", b"</settings><settings/>"),
        ):
            with self.subTest(duplicate=duplicate), self.assertRaisesRegex(
                CuraDefinitionError, "Ambiguous Cura material",
            ):
                inspect_cura_material_settings(MATERIAL.replace(original, duplicate))

    def test_empty_numeric_property_is_not_silently_ignored(self):
        with self.assertRaises(CuraDefinitionError):
            inspect_cura_material_settings(MATERIAL.replace(b"<diameter>2.85</diameter>", b"<diameter/>"))
