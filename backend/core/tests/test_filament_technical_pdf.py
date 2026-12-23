"""Exercise real PDF text extraction without external files or network access."""

from decimal import Decimal
from unittest.mock import patch

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from core.filament_technical_sources import (
    FilamentTechnicalSourceError,
    fetch_filament_technical_source,
)


def _technical_sheet_pdf():
    # A small, self-contained PDF with a standard font and real text content.
    stream = (
        b"BT /F1 12 Tf 40 740 Td (Density: 1.24 g/cm3) Tj "
        b"0 -20 Td (Nozzle temperature: 195-220 C) Tj "
        b"0 -20 Td (Bed temperature: 45-60 C) Tj ET"
    )
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>"
        ),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf.extend(b"%d 0 obj\n" % number + obj + b"\nendobj\n")
    xref = len(pdf)
    pdf.extend(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1))
    for offset in offsets:
        pdf.extend(b"%010d 00000 n \n" % offset)
    pdf.extend(
        b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
        % (len(objects) + 1, xref)
    )
    return bytes(pdf)


@override_settings(CACHES={"default": {
    "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
    "LOCATION": "filament-technical-pdf-tests",
}})
class FilamentTechnicalPDFTests(SimpleTestCase):
    url = "https://example.com/filament-tds.pdf"

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    @patch("core.filament_technical_sources._fetch_source_bytes")
    def test_pdf_text_extraction_and_cached_result(self, fetch):
        fetch.return_value = (self.url, _technical_sheet_pdf(), "application/pdf")
        final_url, result = fetch_filament_technical_source(self.url)

        self.assertEqual(final_url, self.url)
        self.assertEqual(result["density_g_cm3"], Decimal("1.24"))
        self.assertEqual(result["nozzle_temp_min_c"], 195)
        self.assertEqual(result["nozzle_temp_max_c"], 220)
        self.assertEqual(result["bed_temp_min_c"], 45)
        self.assertEqual(result["bed_temp_max_c"], 60)
        self.assertEqual(fetch_filament_technical_source(self.url), (final_url, result))
        fetch.assert_called_once_with(self.url)

    @patch("core.filament_technical_sources._fetch_source_bytes")
    def test_invalid_pdf_reports_controlled_error(self, fetch):
        fetch.return_value = (self.url, b"%PDF-1.4\ninvalid", "application/pdf")
        with self.assertRaisesRegex(FilamentTechnicalSourceError, "could not be parsed"):
            fetch_filament_technical_source(self.url)
