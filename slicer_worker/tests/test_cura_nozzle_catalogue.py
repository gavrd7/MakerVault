"""Cura catalogue-only evidence never grants a worker or printer recipe."""
import os
from pathlib import Path
from unittest import TestCase, skipUnless

from slicer_worker.cura_nozzle_catalogue import _hardware_allowed, signed_nozzle_catalogue
from slicer_worker.cura_profile_service import read_installed_cura_profiles
from slicer_worker.cura_version_store import read_qualified_cura_version


class CuraNozzleMetadataTests(TestCase):
    def test_signed_nozzle_hardware_restriction_is_local_and_explicit(self):
        data = b"""<fdmmaterial xmlns="http://www.ultimaker.com/material">
        <settings><machine><machine_identifier manufacturer="Test" product="Printer"/>
        <hotend id="0.6mm Nozzle"><setting key="hardware compatible">no</setting></hotend></machine></settings>
        </fdmmaterial>"""
        self.assertFalse(_hardware_allowed(data, "Test", ("Printer", "printer_id"), "0.6mm Nozzle"))
        self.assertTrue(_hardware_allowed(data, "Test", ("Printer", "printer_id"), "0.4mm Nozzle"))
        self.assertTrue(_hardware_allowed(data, "Other manufacturer", ("Printer",), "0.6mm Nozzle"))


@skipUnless(os.getenv("MAKERVAULT_CURA_TEST_STORE"), "signed Cura store not provided")
class CuraSignedNozzleCatalogueTests(TestCase):
    def test_explicit_matches_are_not_filtered_by_the_native_witness_matrix(self):
        store = Path(os.environ["MAKERVAULT_CURA_TEST_STORE"]).resolve()
        version = "5.14.0"
        runtime, record = read_qualified_cura_version(store, version)
        receipt = record["source_receipt_sha256"]
        for machine, quality, alternative, sizes in (
            ("artillery_sidewinder_x1", "quality/artillery/artillery_global_standard.inst.cfg", "petg", [.3, .4, .6]),
            ("sovol_sv06", "quality/sovol/sovol_planetary_global_standard.inst.cfg", "abs", [.3, .4, .5, .6]),
            ("creality_ender3v2neo", "quality/creality/base/base_global_standard.inst.cfg", "abs", [.3, .4, .5, .6]),
        ):
            with self.subTest(machine=machine):
                base = {"version": version, "machine": machine, "quality": quality}
                view = read_installed_cura_profiles(store.parent, dict(
                    base, engine="cura", action="nozzle-options", receipt=receipt,
                    material="materials/generic_pla_175.xml.fdm_material",
                ))
                self.assertEqual([entry["nozzle"]["diameter_mm"] for entry in view["options"]], sizes)
                self.assertTrue(all(row["nozzle"]["plain_only"] is True for row in view["options"]))
                view = read_installed_cura_profiles(store.parent, dict(
                    base, engine="cura", action="nozzle-options", receipt=receipt,
                    material=f"materials/generic_{alternative}_175.xml.fdm_material",
                ))
                self.assertFalse(view["options"])
                self.assertTrue(view["catalogue_options"])
                self.assertEqual(signed_nozzle_catalogue(
                    runtime, version, machine, quality, "materials/generic_pla.xml.fdm_material",
                ), (), "A different physical material diameter is not an explicit match")
        self.assertEqual(signed_nozzle_catalogue(
            runtime, version, "sovol_sv06", "quality/artillery/artillery_global_standard.inst.cfg",
            "materials/generic_pla_175.xml.fdm_material",
        ), (), "A different printer family is not a match")
