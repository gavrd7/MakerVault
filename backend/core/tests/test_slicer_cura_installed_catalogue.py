"""Signed staged Cura resource digests feed read-only printer previews."""
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from django.test import SimpleTestCase

from core.slicer_cura_definitions import CuraDefinitionError
from core.slicer_cura_catalogue_search import search_cura_catalogue
from core.slicer_cura_installed_catalogue import (
    inspect_cura_installed_catalogue, inspect_cura_installed_printer,
)


class CuraInstalledCatalogueTests(SimpleTestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        files = {
            "definitions/fdmprinter.def.json":
                b'{"version":2,"name":"FDM base","metadata":{"visible":false}}',
            "definitions/cura_toy.def.json":
                b'{"version":2,"name":"Toy printer","inherits":"fdmprinter",'
                b'"metadata":{"visible":true,"manufacturer":"MakerVault",'
                b'"machine_extruder_trains":{"0":"cura_toy_extruder"},'
                b'"platform_texture":"cura_toy.png"}}',
            "extruders/cura_toy_extruder.def.json":
                b'{"version":2,"name":"Toy extruder"}',
            "quality/cura_toy/standard.inst.cfg":
                b"[general]\nname = Standard\n"
                b"definition = cura_toy\n[metadata]\ntype = quality\n"
                b"[values]\nlayer_height = 0.2\n",
            "materials/toy_pla.xml.fdm_material":
                b'<fdmmaterial xmlns="http://www.ultimaker.com/material">'
                b'<metadata><name><brand>Toy</brand><material>PLA</material>'
                b'</name><GUID>toy-guid</GUID></metadata></fdmmaterial>',
        }
        for path, raw in files.items():
            candidate = self.root / "resources" / path
            candidate.parent.mkdir(parents=True, exist_ok=True)
            candidate.write_bytes(raw)
        self.manifest = {path: sha256(raw).hexdigest()
                         for path, raw in files.items()}
        self.index = self.root / "resource-manifest.json"
        self._index()

    def _index(self, **overrides):
        document = {
            "schema_version": 1, "source": "Ultimaker/Cura",
            "version": "5.14.0", "entries": self.manifest,
            "eligible_files": len(self.manifest),
            "skipped_oversized": 0, "total_bytes": sum(
                (self.root / "resources" / p).stat().st_size for p in self.manifest
            ),
        }
        document.update(overrides)
        self.index.write_text(json.dumps(document))

    def test_verified_printer_material_and_quality_candidates(self):
        result = inspect_cura_installed_catalogue(self.root, "5.14.0")
        self.assertEqual(result.status, "preview_only")
        self.assertEqual(result.version, "5.14.0")
        self.assertEqual(len(result.printers), 1)
        self.assertEqual(result.printers[0]["name"], "Toy printer")
        self.assertEqual(result.printers[0]["manufacturer"], "MakerVault")
        self.assertEqual(result.printers[0]["extruder_trains"],
                         (("0", "cura_toy_extruder"),))
        self.assertIn("quality/cura_toy/standard.inst.cfg",
                      result.instance_candidates)
        self.assertIn("materials/toy_pla.xml.fdm_material",
                      result.material_candidates)

    def test_pinned_machine_preview_reports_procedural_artwork_if_bad_texture(self):
        result = inspect_cura_installed_printer(
            self.root, "5.14.0", "cura_toy",
            quality_path="quality/cura_toy/standard.inst.cfg",
        )
        self.assertEqual(result.status, "preview_only")
        self.assertEqual(result.definition_id, "cura_toy")
        self.assertEqual(result.extruders, ((0, "cura_toy_extruder"),))
        self.assertTrue(result.needs_procedural_artwork)

    def test_signed_resource_catalogue_supports_bounded_preview_search(self):
        catalogue = inspect_cura_installed_catalogue(self.root, "5.14.0")
        printer = search_cura_catalogue(catalogue, query="makerVAULT")
        self.assertEqual(printer.total, 1)
        self.assertEqual(printer.items[0]["definition_id"], "cura_toy")
        self.assertEqual(printer.items[0]["status"], "preview_only")
        quality = search_cura_catalogue(
            catalogue, kind="instances", query="cura_toy", limit=1,
        )
        self.assertEqual(quality.total, 1)
        self.assertEqual(
            quality.items[0]["resource_path"],
            "quality/cura_toy/standard.inst.cfg",
        )
        self.assertEqual(quality.items[0]["version"], "5.14.0")
        self.assertIsNone(quality.next_offset)

    def test_version_and_digest_must_match_original_bundle(self):
        with self.assertRaises(CuraDefinitionError):
            inspect_cura_installed_catalogue(self.root, "5.15.0")
        (self.root / "resources" / "definitions" / "cura_toy.def.json").write_bytes(b'{}')
        with self.assertRaises(CuraDefinitionError):
            inspect_cura_installed_catalogue(self.root, "5.14.0")

    def test_index_cannot_select_unverified_resource_or_extra_source(self):
        injected = dict(self.manifest)
        injected["definitions/../other.def.json"] = "a" * 64
        self._index(entries=injected, eligible_files=len(injected))
        with self.assertRaises(CuraDefinitionError):
            inspect_cura_installed_catalogue(self.root, "5.14.0")
        self._index(source="OtherPublisher")
        with self.assertRaises(CuraDefinitionError):
            inspect_cura_installed_catalogue(self.root, "5.14.0")
