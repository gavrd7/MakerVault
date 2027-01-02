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
    def test_ender3_requires_175_pla_for_both_standard_nozzles(self):
        store = Path(os.environ["MAKERVAULT_CURA_TEST_STORE"]).resolve()
        versions = [v for v in ("5.14.0", "5.14.1") if (store / v).is_dir()]
        self.assertTrue(versions, "Provide a qualified Cura 5.14 store")
        for version in versions:
            with self.subTest(version=version):
                runtime, _ = read_qualified_cura_version(store, version)
                args = (runtime, version, "creality_ender3",
                        "quality/creality/base/base_global_standard.inst.cfg")
                options = signed_nozzle_catalogue(*args, "materials/generic_pla_175.xml.fdm_material")
                pairs = {(row["nozzle"]["diameter_mm"], row["variant_quality_path"]) for row in options}
                for diameter in (0.4, 0.6):
                    self.assertIn((diameter, f"quality/creality/base/base_{diameter}_PLA_standard.inst.cfg"), pairs)
                self.assertEqual(signed_nozzle_catalogue(*args, "materials/generic_pla.xml.fdm_material"), ())

    def test_signed_ender3_nozzle_lists_effective_numeric_defaults(self):
        store = Path(os.environ["MAKERVAULT_CURA_TEST_STORE"]).resolve()
        _, report = read_qualified_cura_version(store, "5.14.0")
        reply = read_installed_cura_profiles(store.parent, {
            "engine": "cura", "action": "nozzle-options", "version": "5.14.0",
            "receipt": report["source_receipt_sha256"], "machine": "creality_ender3",
            "quality": "quality/creality/base/base_global_standard.inst.cfg",
            "material": "materials/generic_pla_175.xml.fdm_material",
        })
        by_size = {row["nozzle"]["diameter_mm"]: row["process_defaults"] for row in reply["options"]}
        for diameter, angle in ((.4, 45), (.6, 56)):
            defaults = by_size[diameter]
            self.assertEqual(defaults["layer_height"], .2)
            self.assertEqual(defaults["outer_wall_width_percent"], 100)
            self.assertEqual(defaults["sparse_infill_density"], 20)
            self.assertEqual(defaults["support_threshold_angle"], angle)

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

    def test_material_bound_global_quality_keeps_distinct_authored_nozzles_catalogue_only(self):
        store = Path(os.environ["MAKERVAULT_CURA_TEST_STORE"]).resolve()
        version = "5.14.0"
        runtime, record = read_qualified_cura_version(store, version)
        receipt = record["source_receipt_sha256"]
        machine = "dagoma_sigma_pro"
        material = "materials/generic_pla_175.xml.fdm_material"
        normal = "quality/dagoma/dagoma_sigma_pro_global_h0.2.inst.cfg"
        fine = "quality/dagoma/dagoma_sigma_pro_global_h0.1.inst.cfg"
        reply = read_installed_cura_profiles(store.parent, {
            "engine": "cura", "action": "nozzle-options", "receipt": receipt,
            "version": version, "machine": machine, "quality": normal, "material": material,
        })
        self.assertFalse(reply["options"])
        self.assertEqual([(row["variant_name"], row["nozzle"]["diameter_mm"])
                          for row in reply["catalogue_options"]],
                         [("Brass 0.4mm", .4), ("Steel 0.4mm", .4),
                          ("Brass 0.8mm", .8), ("Steel 0.8mm", .8)])
        self.assertEqual([row["variant_name"] for row in signed_nozzle_catalogue(
            runtime, version, machine, fine, material,
        )], ["Brass 0.4mm", "Steel 0.4mm"])
        self.assertEqual(signed_nozzle_catalogue(
            runtime, version, machine, normal, "materials/generic_petg_175.xml.fdm_material",
        ), ())
        self.assertEqual(signed_nozzle_catalogue(
            runtime, version, machine, normal.replace("sigma_pro_global", "sigma_pro_dual_global"), material,
        ), ())
        recipe = {field: reply["catalogue_options"][0][field] for field in ("variant_path", "variant_quality_path")}
        from slicer_worker.runner import WorkerError
        with self.assertRaisesRegex(WorkerError, "not an independent global profile"):
            read_installed_cura_profiles(store.parent, {
                "engine": "cura", "action": "nozzle-recipe", "receipt": receipt,
                "version": version, "machine": machine, "quality": normal, "material": material, **recipe,
            })

    def test_nested_elegoo_material_and_nozzle_qualities_follow_the_authored_process(self):
        store = Path(os.environ["MAKERVAULT_CURA_TEST_STORE"]).resolve()
        version = "5.14.0"
        runtime, record = read_qualified_cura_version(store, version)
        base = "quality/elegoo/centauri_carbon"
        selection = {
            "engine": "cura", "action": "nozzle-options", "receipt": record["source_receipt_sha256"],
            "version": version, "machine": "elegoo_centauri_carbon",
            "quality": f"{base}/elegoo_cc_layer_0.24.inst.cfg",
        }
        for material, sizes in (("pla", [.4, .6]), ("petg", [.4, .6]), ("tpu", [.4])):
            with self.subTest(material=material):
                reply = read_installed_cura_profiles(store.parent, {
                    **selection, "material": f"materials/generic_{material}_175.xml.fdm_material",
                })
                self.assertFalse(reply["options"], "Recognition is not slicing qualification")
                self.assertEqual([row["nozzle"]["diameter_mm"] for row in reply["catalogue_options"]], sizes)
                for row in reply["catalogue_options"]:
                    self.assertTrue(row["variant_quality_path"].startswith(f"{base}/{material}/nozzle_"))
                    self.assertTrue(row["variant_quality_path"].endswith("_layer_0.24.inst.cfg"))
        finer = signed_nozzle_catalogue(
            runtime, version, selection["machine"], f"{base}/elegoo_cc_layer_0.20.inst.cfg",
            "materials/generic_petg_175.xml.fdm_material",
        )
        self.assertEqual([row["nozzle"]["diameter_mm"] for row in finer], [.4])
