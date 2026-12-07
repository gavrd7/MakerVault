"""Official Cura artwork must be selected from source-bound release bytes."""
import base64
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from slicer_worker import cura_artwork_service as tested
from slicer_worker.runner import WorkerError


class CuraInstalledArtworkTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Path(temp.name)
        self.runtime = self.store / "cura-versions" / "5.14.0" / "5.14.0"
        self.definitions = self.runtime / "resources" / "definitions"
        self.images = self.runtime / "resources" / "images"
        self.definitions.mkdir(parents=True)
        self.images.mkdir()
        self.index = {}
        self.add("fdmprinter", {"version": 2, "name": "Base",
                                "metadata": {"visible": False}})
        self.add("test_printer", {"version": 2, "name": "Test printer",
                                  "inherits": "fdmprinter",
                                  "metadata": {"visible": True,
                                               "platform_texture": "plate.png"}})
        self.image = b"\x89PNG\r\n\x1a\n" + b"synthetic bytes authenticated as source only"
        (self.images / "plate.png").write_bytes(self.image)
        self.index["images/plate.png"] = sha256(self.image).hexdigest()
        self.receipt = {"candidate_only": True, "source_receipt_sha256": "c" * 64}

    def add(self, name, contents):
        encoded = json.dumps(contents).encode()
        (self.definitions / (name + ".def.json")).write_bytes(encoded)
        self.index["definitions/" + name + ".def.json"] = sha256(encoded).hexdigest()

    def read(self, machine="test_printer"):
        with patch.object(tested, "read_qualified_cura_version",
                          return_value=(self.runtime, self.receipt)):
            with patch.object(tested, "read_cura_resource_manifest",
                              return_value=self.index.copy()):
                return tested.read_installed_cura_artwork(
                    self.store, {"engine": "cura", "action": "artwork",
                                 "version": "5.14.0", "machine_id": machine},
                )

    def test_installed_artwork_never_uses_external_urls(self):
        item = self.read()
        self.assertFalse(item["fallback"])
        self.assertEqual(item["native_texture"], "plate.png")
        self.assertEqual(base64.b64decode(item["base64"]), self.image)
        self.assertEqual(item["source_image_sha256"], sha256(self.image).hexdigest())
        self.assertTrue(item["candidate_only"])
        self.assertNotIn("url", item)

    def test_missing_texture_declares_procedural_fallback(self):
        self.index.pop("images/plate.png")
        item = self.read()
        self.assertTrue(item["fallback"])
        self.assertNotIn("base64", item)

    def test_changed_artwork_source_is_rejected(self):
        (self.images / "plate.png").write_bytes(b"tampered")
        with self.assertRaises(WorkerError):
            self.read()

    def test_untrusted_platform_name_and_hidden_machine_are_rejected(self):
        self.add("test_printer", {"version": 2, "name": "Test printer",
                                  "inherits": "fdmprinter",
                                  "metadata": {"visible": True,
                                               "platform_texture": "../plate.png"}})
        with self.assertRaises(WorkerError):
            self.read()
        self.add("test_printer", {"version": 2, "name": "Test printer",
                                  "inherits": "fdmprinter",
                                  "metadata": {"visible": False,
                                               "platform_texture": "plate.png"}})
        with self.assertRaises(WorkerError):
            self.read()

    def test_malformed_selector_never_accesses_installer(self):
        with self.assertRaises(WorkerError):
            tested.read_installed_cura_artwork(
                self.store, {"engine": "cura", "action": "artwork",
                             "version": "5.14.0", "machine_id": "../escape"},
            )
