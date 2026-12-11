"""Cross-manufacturer Cura preflight integration, entirely offline."""
from hashlib import sha256
from pathlib import Path
from io import BytesIO
from zipfile import ZipFile, ZIP_DEFLATED
from tempfile import TemporaryDirectory

from django.test import SimpleTestCase

from core.slicer_cura_definitions import CuraDefinitionError
from core.slicer_cura_qualification import inspect_verified_cura_printer


class CuraQualificationTests(SimpleTestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.files = {
            "definitions/fdmprinter.def.json": (
                b'{"version":2,"name":"Base","metadata":{"visible":false},'
                b'"settings":{"general":{"type":"category","children":{'
                b'"layer_height":{"type":"float","default_value":0.2},'
                b'"support_enable":{"type":"bool","default_value":false}}}}}'
            ),
            "definitions/creality_base.def.json": (
                b'{"version":2,"name":"Creality Base","inherits":"fdmprinter",'
                b'"metadata":{"visible":false,"manufacturer":"Creality",'
                b'"machine_extruder_trains":{"0":"creality_extruder"}}}'
            ),
            "definitions/creality_ender3.def.json": (
                b'{"version":2,"name":"Ender-3","inherits":"creality_base",'
                b'"metadata":{"visible":true,"quality_definition":"creality_base",'
                b'"platform":"creality_ender3.3mf"}}'
            ),
            "extruders/creality_extruder.def.json": (
                b'{"version":2,"name":"Creality extruder","inherits":"fdmextruder"}'
            ),
            "quality/creality/standard.inst.cfg": (
                b'[general]\ndefinition = creality_base\nname = Standard\n'
                b'[metadata]\ntype = quality\n[values]\nlayer_height = 0.16\n'
            ),
            "quality/anycubic/standard.inst.cfg": (
                b'[general]\ndefinition = anycubic_kobra\nname = Standard\n'
                b'[metadata]\ntype = quality\n[values]\nlayer_height = 0.2\n'
            ),
        }
        self.manifest = {}
        for name, value in self.files.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(value)
            self.manifest[name] = sha256(value).hexdigest()

    def _inspect(self, **options):
        return inspect_verified_cura_printer(
            self.root, self.manifest, "creality_ender3",
            setting_keys=("layer_height", "support_enable"),
            **options,
        )

    def test_family_quality_preview(self):
        candidate = self._inspect(quality_path="quality/creality/standard.inst.cfg")
        self.assertEqual(candidate.status, "preview_only")
        self.assertEqual(candidate.manufacturer, "Creality")
        self.assertEqual(candidate.extruders, ((0, "creality_extruder"),))
        self.assertEqual(candidate.literal_settings, {
            "layer_height": 0.16, "support_enable": False,
        })
        self.assertEqual(candidate.unresolved_settings, ())
        self.assertEqual(candidate.artwork["platform"], "creality_ender3.3mf")
        self.assertTrue(candidate.needs_procedural_artwork)
        self.assertIsNone(candidate.verified_artwork_sources["mesh"])
        self.assertEqual(candidate.compatible_quality_paths,
                         ("quality/creality/standard.inst.cfg",))

    def test_no_quality_selected_keeps_machine_defaults(self):
        candidate = self._inspect()
        self.assertIsNone(candidate.quality_path)
        self.assertEqual(candidate.literal_settings["layer_height"], 0.2)

    def test_unrelated_quality_cannot_be_selected(self):
        with self.assertRaises(CuraDefinitionError):
            self._inspect(quality_path="quality/anycubic/standard.inst.cfg")
        with self.assertRaises(CuraDefinitionError):
            self._inspect(quality_path="../../etc/passwd")

    def test_resource_tampering_rejected_before_catalogue(self):
        (self.root / "definitions" / "creality_base.def.json").write_bytes(b"tampered")
        with self.assertRaises(CuraDefinitionError):
            self._inspect()

    def test_missing_native_extruder_rejected(self):
        manifest = dict(self.manifest)
        del manifest["extruders/creality_extruder.def.json"]
        with self.assertRaises(CuraDefinitionError):
            inspect_verified_cura_printer(
                self.root, manifest, "creality_ender3",
                setting_keys=("layer_height",),
            )

    def test_official_mesh_manifest_is_selected_for_plate_preview(self):
        output = BytesIO()
        with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
            archive.writestr("3D/3dmodel.model", (
                '<model xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">'
                '<resources><object id="1"><mesh><vertices>'
                '<vertex x="0" y="0" z="0"/><vertex x="10" y="0" z="0"/>'
                '<vertex x="0" y="10" z="0"/></vertices><triangles>'
                '<triangle v1="0" v2="1" v3="2"/></triangles>'
                '</mesh></object></resources></model>'
            ))
        mesh = output.getvalue()
        path = "meshes/creality_ender3.3mf"
        (self.root / "meshes").mkdir(exist_ok=True)
        (self.root / path).write_bytes(mesh)
        self.manifest[path] = sha256(mesh).hexdigest()
        candidate = self._inspect()
        self.assertTrue(candidate.needs_procedural_artwork)
        self.assertEqual(candidate.verified_artwork_sources["mesh"], path)
        self.assertEqual(
            candidate.verified_artwork_sources["mesh_sha256"],
            sha256(mesh).hexdigest(),
        )

    def test_pinned_material_preview_does_not_override_slice_settings(self):
        material_path = "materials/generic_pla.xml.fdm_material"
        material = (
            b'<fdmmaterial xmlns="http://www.ultimaker.com/material">'
            b'<metadata><GUID>material-pla-test</GUID></metadata>'
            b'<properties><diameter>1.75</diameter></properties>'
            b'<settings><setting key="print temperature">205</setting>'
            b'<machine><machine_identifier manufacturer="Creality" product="Ender-3"/>'
            b'<setting key="heated bed temperature">55</setting></machine>'
            b'</settings></fdmmaterial>'
        )
        (self.root / "materials").mkdir(exist_ok=True)
        (self.root / material_path).write_bytes(material)
        self.manifest[material_path] = sha256(material).hexdigest()
        result = self._inspect(material_path=material_path)
        self.assertEqual(result.status, "preview_only")
        self.assertEqual(result.material_preview["identity"], "material-pla-test")
        self.assertTrue(result.material_preview["exact_machine_match"])
        self.assertEqual(result.material_preview["machine_values"]["material_bed_temperature"], 55)
        self.assertEqual(result.material_preview["generic_values"]["material_diameter"], 1.75)
        self.assertNotIn("material_print_temperature", result.literal_settings)

    def test_unverified_material_path_cannot_be_selected(self):
        with self.assertRaises(CuraDefinitionError):
            self._inspect(material_path="materials/unreviewed.xml.fdm_material")
        with self.assertRaises(CuraDefinitionError):
            self._inspect(material_path="../materials/pla.xml.fdm_material")

    def test_tool_stack_keeps_quality_extruder_and_material_layers_separate(self):
        additions = {
            "extruders/fdmextruder.def.json": (
                b'{"version":2,"name":"Base extruder","settings":'
                b'{"layer_height":{"type":"float","default_value":0.3}}}'
            ),
            "materials/pla.xml.fdm_material": (
                b'<fdmmaterial xmlns="http://www.ultimaker.com/material">'
                b'<metadata><GUID>pla-test</GUID></metadata>'
                b'<settings><setting key="print temperature">205</setting>'
                b'</settings></fdmmaterial>'
            ),
        }
        for path, raw in additions.items():
            target = self.root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
            self.manifest[path] = sha256(raw).hexdigest()
        candidate = self._inspect(
            quality_path="quality/creality/standard.inst.cfg",
            tool_selections={0: {"material_path": "materials/pla.xml.fdm_material"}},
        )
        stack, = candidate.tool_stacks
        self.assertEqual(stack["tool"], 0)
        self.assertEqual(stack["machine_quality_values"]["layer_height"], 0.16)
        self.assertEqual(stack["extruder_values"]["layer_height"], 0.3)
        self.assertEqual(stack["material"]["generic_values"]["material_print_temperature"], 205)
        self.assertEqual(stack["status"], "preview_only")
        self.assertNotIn("material_print_temperature", candidate.literal_settings)

    def test_tool_stack_rejects_unknown_or_boolean_indices(self):
        for index in (1, True, "0"):
            with self.subTest(index=index), self.assertRaises(CuraDefinitionError):
                self._inspect(tool_selections={index: {}})

    def test_tool_variant_is_bound_to_verified_machine(self):
        additions = {
            "extruders/fdmextruder.def.json": b'{"version":2,"name":"Base extruder"}',
            "variants/ender3_06.inst.cfg": (
                b'[general]\nname = 0.6 mm\ndefinition = creality_ender3\n'
                b'[metadata]\ntype = variant\n[values]\nmachine_nozzle_size = 0.6\n'
            ),
            "variants/unrelated.inst.cfg": (
                b'[general]\nname = Other\ndefinition = anycubic_kobra\n'
                b'[metadata]\ntype = variant\n[values]\nmachine_nozzle_size = 0.4\n'
            ),
        }
        for path, raw in additions.items():
            target = self.root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
            self.manifest[path] = sha256(raw).hexdigest()
        candidate = self._inspect(tool_selections={
            0: {"variant_path": "variants/ender3_06.inst.cfg"},
        })
        self.assertEqual(candidate.tool_stacks[0]["variant"]["nozzle_diameter"], 0.6)
        for path in ("variants/unrelated.inst.cfg", "variants/missing.inst.cfg"):
            with self.subTest(path=path), self.assertRaises(CuraDefinitionError):
                self._inspect(tool_selections={0: {"variant_path": path}})
