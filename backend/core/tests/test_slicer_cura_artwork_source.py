"""Official Cura image/mesh preflight without remote fetches."""
from hashlib import sha256
from io import BytesIO
from zipfile import ZipFile, ZIP_DEFLATED

from django.test import SimpleTestCase
from PIL import Image

from core.slicer_cura_artwork_source import resolve_verified_cura_artwork
from core.slicer_cura_definitions import CuraDefinitionError


class CuraArtworkSourceTests(SimpleTestCase):
    def setUp(self):
        output = BytesIO()
        Image.new("RGB", (8, 8), (10, 40, 90)).save(output, format="PNG")
        self.texture = output.getvalue()
        geometry = BytesIO()
        with ZipFile(geometry, "w", compression=ZIP_DEFLATED) as archive:
            archive.writestr("3D/3dmodel.model", (
                '<model xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">'
                '<resources><object id="1"><mesh><vertices>'
                '<vertex x="0" y="0" z="0"/><vertex x="10" y="0" z="0"/>'
                '<vertex x="0" y="10" z="0"/></vertices><triangles>'
                '<triangle v1="0" v2="1" v3="2"/></triangles>'
                '</mesh></object></resources></model>'
            ))
        self.mesh = geometry.getvalue()
        self.metadata = {"platform_texture": "Test printer.png",
                         "platform": "Atom 3 bed.3mf"}
        self.files = {
            "images/Test printer.png": self.texture,
            "meshes/Atom 3 bed.3mf": self.mesh,
        }
        self.manifest = {
            key: sha256(value).hexdigest() for key, value in self.files.items()
        }

    def test_verified_texture_and_mesh_candidate(self):
        result = resolve_verified_cura_artwork(
            self.metadata, self.files, self.manifest,
        )
        self.assertFalse(result.fallback)
        self.assertEqual(result.native_texture, "images/Test printer.png")
        self.assertEqual(result.native_mesh, "meshes/Atom 3 bed.3mf")
        self.assertEqual(result.mesh_sha256, sha256(self.mesh).hexdigest())
        self.assertTrue(result.texture_png.startswith(b"\x89PNG\r\n\x1a\n"))

    def test_no_assets_invokes_shared_procedural_fallback(self):
        result = resolve_verified_cura_artwork(self.metadata, {}, {})
        self.assertTrue(result.fallback)
        self.assertIsNone(result.native_mesh)
        self.assertIsNone(result.native_texture)

    def test_unrelated_profile_cannot_reference_remote_artwork(self):
        with self.assertRaises(CuraDefinitionError):
            resolve_verified_cura_artwork(
                {"platform_texture": "https://example.test/a.png"}, {}, {},
            )

    def test_unverified_image_and_mesh_fail_closed(self):
        invalid = dict(self.manifest)
        invalid["images/Test printer.png"] = "0" * 64
        with self.assertRaises(CuraDefinitionError):
            resolve_verified_cura_artwork(self.metadata, self.files, invalid)
        invalid = dict(self.manifest)
        invalid["meshes/Atom 3 bed.3mf"] = "0" * 64
        with self.assertRaises(CuraDefinitionError):
            resolve_verified_cura_artwork(self.metadata, self.files, invalid)

    def test_mesh_only_keeps_procedural_background_until_mesh_rendering(self):
        files = {"meshes/Atom 3 bed.3mf": self.mesh}
        manifest = {"meshes/Atom 3 bed.3mf": sha256(self.mesh).hexdigest()}
        result = resolve_verified_cura_artwork(self.metadata, files, manifest)
        self.assertIsNone(result.texture_png)
        self.assertTrue(result.fallback)

    def test_hash_valid_but_invalid_native_mesh_is_rejected(self):
        files = dict(self.files)
        files["meshes/Atom 3 bed.3mf"] = b"not a valid 3MF archive"
        manifest = {key: sha256(value).hexdigest() for key, value in files.items()}
        with self.assertRaises(CuraDefinitionError):
            resolve_verified_cura_artwork(self.metadata, files, manifest)
