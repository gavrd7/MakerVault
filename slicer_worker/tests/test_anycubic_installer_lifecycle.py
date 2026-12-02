"""Managed Anycubic lifecycle is version-aware but never approves mirror assets."""
from unittest import TestCase
from unittest.mock import patch

from slicer_worker.engine_installer_service import (
    SUPPORTED, start_install, start_lifecycle,
)


class AnycubicManagedInstallTests(TestCase):
    def test_official_download_remains_unavailable_without_vendor_provenance(self):
        self.assertEqual(SUPPORTED["anycubicslicernext"],
                         "ANYCUBIC-3D/AnycubicSlicerNext")
        with patch("slicer_worker.engine_installer_service.release_catalogue",
                   return_value=[]):
            with self.assertRaisesRegex(ValueError, "not in the approved"):
                start_install("anycubicslicernext", "2.0.0.7", "a" * 64)
        with self.assertRaisesRegex(ValueError, "Unknown engine release"):
            start_install("anycubicslicernext", "2.0.0", "a" * 64)

    def test_installed_four_component_versions_use_existing_lifecycle(self):
        with patch("slicer_worker.engine_installer_service.installed_versions",
                   return_value={"anycubicslicernext": []}):
            with self.assertRaisesRegex(ValueError, "unavailable"):
                start_lifecycle("anycubicslicernext", "2.0.0.7", "activate")
            with self.assertRaisesRegex(ValueError, "Invalid installed"):
                start_lifecycle("anycubicslicernext", "../../etc", "activate")
