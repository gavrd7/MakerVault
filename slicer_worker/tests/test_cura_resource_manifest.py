"""Cura release-bound resource indices reject arbitrary local profile content."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from backend.core.slicer_cura_preview_contract import MAX_ARTWORK_SOURCE_BYTES
from slicer_worker.cura_resource_manifest import (
    create_cura_resource_manifest, read_cura_resource_manifest,
)
from slicer_worker.runner import WorkerError


class CuraResourceManifestTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.resources = self.root / "resources"
        defs = self.resources / "definitions"
        extruders = self.resources / "extruders"
        defs.mkdir(parents=True)
        extruders.mkdir()
        (defs / "fdmprinter.def.json").write_bytes(b'{"version":2,"name":"base"}')
        (extruders / "fdmextruder.def.json").write_bytes(
            b'{"version":2,"name":"extruder"}')
        (self.resources / "images").mkdir()
        (self.resources / "images" / "bed.png").write_bytes(b"fake official bed image")

    def test_create_read_immutable_hash_index(self):
        output = create_cura_resource_manifest(self.root, "5.14.0")
        self.assertTrue(output.exists())
        entries = read_cura_resource_manifest(self.root, "5.14.0")
        self.assertEqual(set(entries), {
            "definitions/fdmprinter.def.json", "extruders/fdmextruder.def.json",
            "images/bed.png",
        })
        self.assertEqual(len(entries["images/bed.png"]), 64)
        with self.assertRaises(WorkerError):
            create_cura_resource_manifest(self.root, "5.14.0")

    def test_excludes_unapproved_resources_and_paths(self):
        (self.resources / "images" / "unsafe.exe").write_bytes(b"binary")
        (self.resources / "images" / "notallowed.svg").write_text("<svg/>")
        (self.resources / "external-def.json").write_bytes(b"unapproved")
        create_cura_resource_manifest(self.root, "5.14.0")
        entries = read_cura_resource_manifest(self.root, "5.14.0")
        self.assertEqual(len(entries), 3)

    def test_indexes_native_nested_quality_at_the_same_bound_as_selectors(self):
        from backend.core.slicer_cura_preview_contract import preview_nozzle_selection
        from backend.core.slicer_cura_resources import validate_resource_path

        relative = "quality/brand/model/material/nozzle/sample.inst.cfg"
        excluded = (
            relative.replace("/nozzle/", "/nozzle/extra/"),
            relative.replace("quality/", "variants/"),
        )
        for path in (relative, *excluded):
            location = self.resources / path
            location.parent.mkdir(parents=True, exist_ok=True)
            location.write_text("[general]\nname = Stock\n[metadata]\ntype = quality\n")
        create_cura_resource_manifest(self.root, "5.14.0")
        entries = read_cura_resource_manifest(self.root, "5.14.0")
        self.assertIn(validate_resource_path(relative), entries)
        self.assertTrue(set(excluded).isdisjoint(entries))
        variant = "variants/brand/nozzle.inst.cfg"
        self.assertEqual(preview_nozzle_selection(variant, relative)["variant_quality_path"], relative)
        for path in (*excluded, relative.replace("/material/", "/../")):
            with self.subTest(path=path), self.assertRaises(ValueError):
                preview_nozzle_selection(variant, path)

    def test_skips_oversized_optional_images_without_approving_them(self):
        (self.resources / "images" / "fits.png").write_bytes(b"x" * MAX_ARTWORK_SOURCE_BYTES)
        (self.resources / "images" / "too_big.png").write_bytes(b"x" * (MAX_ARTWORK_SOURCE_BYTES + 1))
        output = create_cura_resource_manifest(self.root, "5.14.0")
        doc = json.loads(output.read_text())
        self.assertEqual(doc["skipped_oversized"], 1)
        entries = read_cura_resource_manifest(self.root, "5.14.0")
        self.assertIn("images/fits.png", entries)
        self.assertNotIn("images/too_big.png", entries)

    def test_symlinked_file_cannot_be_indexed(self):
        target = self.root / "untrusted"
        target.write_bytes(b"pretend official")
        (self.resources / "images" / "bed.png").unlink()
        (self.resources / "images" / "bed.png").symlink_to(target)
        with self.assertRaises(WorkerError):
            create_cura_resource_manifest(self.root, "5.14.0")

    def test_identity_or_digest_mutation_rejected(self):
        output = create_cura_resource_manifest(self.root, "5.14.0")
        original = json.loads(output.read_text())
        for change in (
            {"source": "OtherCura"},
            {"version": "5.15.0"},
            {"schema_version": True},
            {"eligible_files": 2},
            {"total_bytes": -1},
        ):
            with self.subTest(change=change):
                output.unlink()
                output.write_text(json.dumps({**original, **change}))
                with self.assertRaises(WorkerError):
                    read_cura_resource_manifest(self.root, "5.14.0")
        output.unlink()
        original["entries"]["images/bed.png"] = "../invalid"
        output.write_text(json.dumps(original))
        with self.assertRaises(WorkerError):
            read_cura_resource_manifest(self.root, "5.14.0")

    def test_unrecognised_version_never_uses_nearest_installed_version(self):
        create_cura_resource_manifest(self.root, "5.14.0")
        with self.assertRaises(WorkerError):
            read_cura_resource_manifest(self.root, "5.15.0")
