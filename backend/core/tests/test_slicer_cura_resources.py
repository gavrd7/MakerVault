"""Offline Cura resource catalogue tests: no network or worker needed."""
from django.test import SimpleTestCase

from core.slicer_cura_definitions import CuraDefinitionError
from core.slicer_cura_resources import (
    inspect_resource_bundle, matching_machine_instances, qualified_machine_extruders, compatible_machine_quality_instances, parse_instance, parse_material, validate_resource_path,
)


class CuraResourceTests(SimpleTestCase):
    def test_cross_manufacturer_printer_and_profiles(self):
        resources = {
            "definitions/fdmprinter.def.json":
                b'{"version":2,"name":"Base","metadata":{"visible":false,"manufacturer":"Generic"}}',
            "definitions/creality_test.def.json":
                b'{"version":2,"name":"Creality test","inherits":"fdmprinter",'
                b'"metadata":{"visible":true,"manufacturer":"Creality3D",'
                b'"machine_extruder_trains":{"0":"test_extruder"},'
                b'"platform":"test_platform.obj","platform_texture":"test.png"}}',
            "quality/creality/test.inst.cfg":
                b"[general]\nname = Test quality\n[metadata]\ntype = quality\n"
                b"definition = creality_test\n[values]\nlayer_height = 0.2\n",
            "materials/generic_pla.xml.fdm_material":
                b'<fdmmaterial xmlns="http://www.ultimaker.com/material">'
                b'<metadata><name><brand>Generic</brand><material>PLA</material>'
                b'<color>Yellow</color></name><GUID>abc</GUID>'
                b'<color_code>#ffff00</color_code></metadata></fdmmaterial>',
        }
        result = inspect_resource_bundle(resources)
        self.assertEqual(len(result["machines"]), 1)
        machine = result["machines"][0]
        self.assertEqual(machine.definition_id, "creality_test")
        self.assertEqual(machine.manufacturer, "Creality3D")
        self.assertEqual(machine.extruder_trains, (("0", "test_extruder"),))
        self.assertEqual(machine.artwork["platform_texture"], "test.png")
        self.assertEqual(result["instances"]["quality/creality/test.inst.cfg"]["values"]["layer_height"], "0.2")
        self.assertEqual(result["materials"]["materials/generic_pla.xml.fdm_material"]["material"], "PLA")

    def test_never_evaluate_quality_expressions(self):
        parsed = parse_instance(
            "[general]\nname = Quality\n[metadata]\ntype = quality\n"
            "[values]\nspeed = __import__('os').system('false')\n"
        )
        self.assertIn("__import__", parsed["values"]["speed"])

    def test_reject_unapproved_resource_paths(self):
        for path in ("../resources/definitions/a.def.json",
                     "definitions/../../x.def.json",
                     "https://example.test/resources/definitions/x.def.json",
                     "plugins/arbitrary.py", "materials/fake.xml"):
            with self.subTest(path=path), self.assertRaises(CuraDefinitionError):
                validate_resource_path(path)

    def test_reject_duplicate_and_malformed_ini(self):
        with self.assertRaises(CuraDefinitionError):
            parse_instance("[general]\nname = A\nname = B\n[metadata]\ntype = quality\n")
        with self.assertRaises(CuraDefinitionError):
            parse_instance("[general]\nname = A\n")

    def test_xml_external_entity_rejected(self):
        malicious = (b'<!DOCTYPE fdmmaterial [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
                     b'<fdmmaterial xmlns="http://www.ultimaker.com/material">'
                     b'<metadata><name><brand>&xxe;</brand></name></metadata></fdmmaterial>')
        with self.assertRaises(Exception):
            parse_material(malicious)

    def test_extruder_path_and_metadata_rejected(self):
        with self.assertRaises(CuraDefinitionError):
            inspect_resource_bundle({
                "definitions/bad.def.json":
                    b'{"version":2,"name":"Bad","metadata":{"visible":true,'
                    b'"machine_extruder_trains":{"0":"../unsafe"}}}'
            })

    def test_missing_parent_fails_closed(self):
        with self.assertRaises(CuraDefinitionError):
            inspect_resource_bundle({
                "definitions/test.def.json":
                    b'{"version":2,"name":"Test","inherits":"missing","metadata":{"visible":true}}'
            })

    def test_inherited_visibility_includes_machine(self):
        resources = {
            "definitions/base.def.json":
                b'{"version":2,"name":"Base","metadata":{"visible":true}}',
            "definitions/child.def.json":
                b'{"version":2,"name":"Child","inherits":"base","metadata":{"manufacturer":"Test"}}',
        }
        machines = inspect_resource_bundle(resources)["machines"]
        self.assertEqual([m.definition_id for m in machines], ["base", "child"])
        self.assertEqual(machines[1].manufacturer, "Test")

    def test_official_extruder_definition_is_indexed(self):
        resources = {
            "definitions/test.def.json":
                b'{"version":2,"name":"Test printer","metadata":{"visible":true,'
                b'"machine_extruder_trains":{"0":"test_extruder_0"}}}',
            "extruders/test_extruder_0.def.json":
                b'{"version":2,"name":"Extruder 0","inherits":"fdmextruder",'
                b'"metadata":{"machine":"test"}}',
        }
        result = inspect_resource_bundle(resources)
        self.assertEqual(result["machines"][0].extruder_trains,
                         (("0", "test_extruder_0"),))
        self.assertEqual(result["extruders"]["test_extruder_0"]["name"], "Extruder 0")

    def test_upstream_cura_quality_general_definition_reference(self):
        raw = (
            "[general]\n"
            "definition = anycubic_kobra\n"
            "name = Suggested parameters for PLA_V1.0\n"
            "version = 4\n"
            "[metadata]\n"
            "global_quality = True\n"
            "quality_type = pla\n"
            "type = quality\n"
            "[values]\n"
            "layer_height = 0.2\n"
        )
        parsed = parse_instance(raw)
        self.assertEqual(parsed["definition"], "anycubic_kobra")
        self.assertEqual(parsed["type"], "quality")
        self.assertEqual(parsed["values"]["layer_height"], "0.2")

    def test_quality_selection_never_substitutes_another_printer(self):
        instances = {
            "quality/anycubic/pla.inst.cfg": {
                "definition": "anycubic_kobra", "type": "quality", "name": "PLA",
            },
            "quality/creality/pla.inst.cfg": {
                "definition": "creality_base", "type": "quality", "name": "PLA",
            },
        }
        selected = matching_machine_instances({"instances": instances},
                                             "anycubic_kobra", kind="quality")
        self.assertEqual(set(selected), {"quality/anycubic/pla.inst.cfg"})
        self.assertEqual(matching_machine_instances(
            {"instances": instances}, "unknown_printer"), {})
        with self.assertRaises(CuraDefinitionError):
            matching_machine_instances({"instances": instances}, "../printer")

    def test_cross_vendor_machine_requires_same_bundle_extruders(self):
        source = {
            "definitions/dual.def.json":
                b'{"version":2,"name":"Dual printer","metadata":{"visible":true,'
                b'"manufacturer":"Generic","machine_extruder_trains":'
                b'{"0":"dual_left","1":"dual_right"}}}',
            "extruders/dual_left.def.json":
                b'{"version":2,"name":"Left extruder"}',
        }
        partial = inspect_resource_bundle(source)
        with self.assertRaises(CuraDefinitionError):
            qualified_machine_extruders(partial, "dual")
        source["extruders/dual_right.def.json"] = b'{"version":2,"name":"Right extruder"}'
        complete = inspect_resource_bundle(source)
        self.assertEqual(qualified_machine_extruders(complete, "dual"),
                         ((0, "dual_left"), (1, "dual_right")))

    def test_missing_or_sparse_extruder_indices_are_rejected(self):
        catalogue = inspect_resource_bundle({
            "definitions/sparse.def.json":
                b'{"version":2,"name":"Sparse","metadata":{"visible":true,'
                b'"machine_extruder_trains":{"0":"first","2":"third"}}}',
            "extruders/first.def.json": b'{"version":2,"name":"First"}',
            "extruders/third.def.json": b'{"version":2,"name":"Third"}',
        })
        with self.assertRaises(CuraDefinitionError):
            qualified_machine_extruders(catalogue, "sparse")

    def test_official_quality_family_inheritance_for_creality_ender3(self):
        definitions = {
            "fdmprinter": b'{"version":2,"name":"Generic base"}',
            "creality_base": b'{"version":2,"name":"Creality base","inherits":"fdmprinter"}',
            "creality_ender3": b'{"version":2,"name":"Ender3","inherits":"creality_base",'
                             b'"metadata":{"quality_definition":"creality_base"}}',
            "anycubic_kobra": b'{"version":2,"name":"Kobra","inherits":"fdmprinter"}',
        }
        catalogue = {"instances": {
            "quality/creality/draft.inst.cfg": {
                "definition": "creality_base", "type": "quality", "values": {"layer_height": "0.2"},
            },
            "quality/creality/enderv3.inst.cfg": {
                "definition": "creality_ender3", "type": "quality", "values": {"layer_height": "0.24"},
            },
            "quality/anycubic/pla.inst.cfg": {
                "definition": "anycubic_kobra", "type": "quality", "values": {},
            },
            "quality/base/generic.inst.cfg": {
                "definition": "fdmprinter", "type": "quality", "values": {},
            },
        }}
        matched = compatible_machine_quality_instances(
            catalogue, "creality_ender3", definitions
        )
        self.assertEqual(set(matched), {
            "quality/creality/draft.inst.cfg",
            "quality/creality/enderv3.inst.cfg",
        })

    def test_quality_definition_not_in_ancestry_is_rejected(self):
        definitions = {
            "base": b'{"version":2,"name":"Base"}',
            "printer": b'{"version":2,"name":"Printer","inherits":"base",'
                       b'"metadata":{"quality_definition":"unrelated_vendor"}}',
        }
        with self.assertRaises(CuraDefinitionError):
            compatible_machine_quality_instances({"instances": {}}, "printer", definitions)

    def test_quality_without_explicit_family_never_uses_unrelated_base(self):
        definitions = {
            "base": b'{"version":2,"name":"Base"}',
            "printer": b'{"version":2,"name":"Printer","inherits":"base"}',
        }
        candidates = {"instances": {
            "quality/base/common.inst.cfg": {"definition": "base", "type": "quality"},
            "quality/printer/own.inst.cfg": {"definition": "printer", "type": "quality"},
        }}
        self.assertEqual(
            set(compatible_machine_quality_instances(candidates, "printer", definitions)),
            {"quality/printer/own.inst.cfg"},
        )
