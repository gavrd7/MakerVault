"""No-network file integrity checks for the Cura resource loader."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from django.test import SimpleTestCase

from core.slicer_cura_definitions import CuraDefinitionError
from core.slicer_cura_resource_loader import read_verified_resource_bundle


class CuraResourceLoaderTests(SimpleTestCase):
    def test_digest_verified_local_resource(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            folder = root / "definitions"
            folder.mkdir()
            raw = b'{"version":2,"name":"Cura machine"}'
            (folder / "test.def.json").write_bytes(raw)
            manifest = {"definitions/test.def.json": sha256(raw).hexdigest()}
            self.assertEqual(read_verified_resource_bundle(root, manifest),
                             {"definitions/test.def.json": raw})

    def test_modified_asset_fails_closed(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "definitions").mkdir()
            (root / "definitions" / "test.def.json").write_bytes(b"tampered")
            with self.assertRaises(CuraDefinitionError):
                read_verified_resource_bundle(
                    root, {"definitions/test.def.json": sha256(b"original").hexdigest()}
                )

    def test_symlinked_entry_is_rejected(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "definitions").mkdir()
            outside = root / "outside.txt"
            outside.write_text("dummy")
            (root / "definitions" / "test.def.json").symlink_to(outside)
            with self.assertRaises(CuraDefinitionError):
                read_verified_resource_bundle(
                    root, {"definitions/test.def.json": sha256(b"dummy").hexdigest()}
                )

    def test_unlisted_arbitrary_path_is_rejected(self):
        with TemporaryDirectory() as temp:
            with self.assertRaises(CuraDefinitionError):
                read_verified_resource_bundle(
                    Path(temp), {"definitions/../secrets": "a" * 64}
                )

    def test_unverified_digest_fails(self):
        with TemporaryDirectory() as temp:
            with self.assertRaises(CuraDefinitionError):
                read_verified_resource_bundle(
                    Path(temp), {"definitions/test.def.json": "not-a-sha"}
                )
