"""Cura artwork decoder must remain bounded and independent of imported URLs."""
from hashlib import sha256
from io import BytesIO

from django.test import SimpleTestCase
from PIL import Image, PngImagePlugin

from core.slicer_cura_artwork import normalize_official_cura_texture
from core.slicer_cura_definitions import CuraDefinitionError
from core.slicer_cura_preview_contract import MAX_ARTWORK_SOURCE_BYTES


class CuraArtworkTests(SimpleTestCase):
    @staticmethod
    def _source():
        stream = BytesIO()
        Image.new("RGB", (8, 8), (12, 50, 80)).save(stream, format="PNG")
        return stream.getvalue()

    def test_official_texture_normalizes_to_png(self):
        raw = self._source()
        result = normalize_official_cura_texture(
            {"platform_texture": "PrinterBed.png"}, raw, sha256(raw).hexdigest()
        )
        self.assertEqual(result["filename"], "PrinterBed.png")
        self.assertEqual(result["sha256"], sha256(result["png"]).hexdigest())
        with Image.open(BytesIO(result["png"])) as im:
            self.assertEqual(im.mode, "RGBA")
            self.assertEqual(im.size, (8, 8))

    def test_digest_mismatch_fails_closed(self):
        with self.assertRaises(CuraDefinitionError):
            normalize_official_cura_texture(
                {"platform_texture": "PrinterBed.png"}, self._source(), "0" * 64
            )

    def test_filename_cannot_redirect_fetch_to_untrusted_host(self):
        with self.assertRaises(CuraDefinitionError):
            normalize_official_cura_texture(
                {"platform_texture": "https://untrusted.test/a.png"},
                self._source(), sha256(self._source()).hexdigest()
            )

    def test_corrupted_and_oversized_images_are_rejected(self):
        for raw in (b"not an image", self._source() + b"a" * MAX_ARTWORK_SOURCE_BYTES):
            with self.subTest(size=len(raw)), self.assertRaises(CuraDefinitionError):
                normalize_official_cura_texture(
                    {"platform_texture": "bed.png"}, raw, sha256(raw).hexdigest()
                )

    def test_normalized_artwork_does_not_retain_image_metadata(self):
        stream = BytesIO()
        metadata = PngImagePlugin.PngInfo()
        metadata.add_text("Comment", "publisher source metadata")
        Image.new("RGBA", (4, 4), (10, 20, 30, 255)).save(
            stream, format="PNG", pnginfo=metadata, icc_profile=b"source color profile",
        )
        raw = stream.getvalue()
        result = normalize_official_cura_texture({"platform_texture": "bed.png"}, raw, sha256(raw).hexdigest())
        with Image.open(BytesIO(result["png"])) as clean:
            self.assertNotIn("Comment", clean.info)
            self.assertNotIn("icc_profile", clean.info)
            self.assertEqual(clean.getpixel((0, 0)), (10, 20, 30, 255))

    def test_no_texture_returns_fallback_signal(self):
        self.assertIsNone(normalize_official_cura_texture({}, b"", ""))
