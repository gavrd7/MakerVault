"""Authenticated Cura catalogue candidate results must stay source-bound."""
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from slicer_worker import cura_profile_service as tested
from slicer_worker.runner import WorkerError


class CuraProfileServiceTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Path(temp.name)
        self.runtime = self.store / "cura-versions" / "5.14.0" / "5.14.0"
        self.definitions = self.runtime / "resources" / "definitions"
        self.definitions.mkdir(parents=True)
        self.index = {}
        self.add("fdmprinter", {"version": 2, "name": "Base",
                                "metadata": {"visible": False,
                                             "machine_extruder_trains": {"0": "fdmextruder"}}})
        self.add("visible_vendor", {"version": 2, "name": "Vendor",
                                    "inherits": "fdmprinter",
                                    "metadata": {"visible": True, "manufacturer": "Vendor"}})
        self.add("printer_with_inherited_visibility", {
            "version": 2, "name": "Original printer",
            "inherits": "visible_vendor", "metadata": {},
        })
        self.add("hidden", {"version": 2, "name": "Hidden machine",
                            "inherits": "fdmprinter"})
        self.index["materials/GenericPLA.xml.fdm_material"] = "a" * 64
        self.index["quality/vendor/draft.inst.cfg"] = "b" * 64
        self.receipt = {"candidate_only": True,
                        "source_receipt_sha256": "c" * 64}

    def add(self, name, record):
        encoded = json.dumps(record).encode()
        (self.definitions / (name + ".def.json")).write_bytes(encoded)
        self.index["definitions/" + name + ".def.json"] = sha256(encoded).hexdigest()

    def search(self, **options):
        payload = {"engine": "cura", "action": "search", "version": "5.14.0",
                   "kind": "printers", "query": "", "offset": 0, "limit": 50}
        payload.update(options)
        with patch.object(tested, "read_qualified_cura_version",
                          return_value=(self.runtime, self.receipt)):
            with patch.object(tested, "read_cura_resource_manifest",
                              return_value=self.index.copy()):
                return tested.read_installed_cura_profiles(self.store, payload)

    def test_cura_printer_inheritance_is_visible_and_does_not_export_internal_marker(self):
        response = self.search(query="Original", limit=1)
        self.assertEqual(response["total"], 1)
        item = response["items"][0]
        self.assertEqual(item["manufacturer"], "Vendor")
        self.assertEqual(item["name"], "Original printer")
        self.assertEqual(item["native_extruder_trains"], 1)
        self.assertNotIn("_visible", item)
        self.assertTrue(response["candidate_only"])
        self.assertEqual(response["source_receipt_sha256"], "c" * 64)

    def test_search_matches_terms_across_manufacturer_and_model(self):
        for query in ("Vendor Original", "original  VENDOR", "printer vendor"):
            with self.subTest(query=query):
                self.assertEqual(self.search(query=query)["total"], 1)
        self.assertEqual(self.search(query="Vendor missing")["total"], 0)

    def test_read_only_material_and_quality_pages(self):
        self.assertEqual(self.search(kind="materials")["items"][0]["resource_path"],
                         "materials/GenericPLA.xml.fdm_material")
        self.assertEqual(self.search(kind="instances")["items"][0]["resource_path"],
                         "quality/vendor/draft.inst.cfg")
        self.assertEqual(self.search(query="", limit=1)["next_offset"], 1)

    def test_query_and_identity_fail_closed(self):
        invalid = (
            {"query": "anything;G28"},
            {"kind": "../printers"},
            {"offset": True},
            {"limit": 0},
            {"limit": 1000},
            {"version": "../5.14.0"},
        )
        for params in invalid:
            with self.subTest(params=params):
                with self.assertRaises((WorkerError, ValueError)):
                    if params.get("version") == "../5.14.0":
                        with patch.object(tested, "read_qualified_cura_version",
                                          side_effect=WorkerError("unsafe version")):
                            tested.read_installed_cura_profiles(self.store, {
                                "engine": "cura", "action": "search",
                                "version": "../5.14.0", "kind": "printers",
                                "query": "", "offset": 0, "limit": 20,
                            })
                    else:
                        self.search(**params)

    def test_tampered_machine_metadata_is_rejected(self):
        (self.definitions / "visible_vendor.def.json").write_text(
            '{"version":2,"name":"Changed", "metadata":{"visible":true}}',
        )
        with self.assertRaises(WorkerError):
            self.search()

    def test_version_inventory_exposes_no_active_production_choice(self):
        with patch.object(tested, "read_qualified_cura_inventory",
                          return_value=(({"version": "5.14.0",
                                          "status": "baseline_qualified",
                                          "candidate_only": True},), None)):
            result = tested.read_installed_cura_profiles(
                self.store, {"engine": "cura", "action": "versions"},
            )
        self.assertEqual(result["status"], "preview_only")
        self.assertNotIn("active_version", result)
        with self.assertRaises(WorkerError):
            tested.read_installed_cura_profiles(self.store, {
                "engine": "cura", "action": "versions", "force": True,
            })

    def test_non_string_catalogue_kind_is_rejected(self):
        for kind in (None, [], {}, 1):
            with self.subTest(kind=kind), self.assertRaises(WorkerError):
                self.search(kind=kind)

    def test_non_string_parent_is_rejected(self):
        for parent in ([], {}, 1, False):
            with self.subTest(parent=parent):
                self.add("malformed_parent", {"version": 2, "name": "Malformed",
                                              "inherits": parent})
                with self.assertRaises(WorkerError):
                    self.search()

    def test_cross_manufacturer_catalogue_preserves_physical_tool_topology(self):
        for machine, manufacturer, count in (
            ("creality_fixture", "Creality", 1),
            ("ultimaker_fixture", "UltiMaker", 2),
            ("prusa_fixture", "Prusa Research", 5),
            ("anycubic_fixture", "Anycubic", 1),
        ):
            self.add(machine, {"version": 2, "name": machine,
                               "inherits": "fdmprinter", "metadata": {
                                   "visible": True, "manufacturer": manufacturer,
                                   "machine_extruder_trains": {
                                       str(i): "fdmextruder" for i in range(count)
                                   },
                               }})
            result = self.search(query=manufacturer)
            self.assertEqual(result["total"], 1)
            self.assertEqual(result["items"][0]["definition_id"], machine)
            self.assertEqual(result["items"][0]["native_extruder_trains"], count)
            self.assertEqual(result["items"][0]["status"], "preview_only")

    def test_material_variant_and_quality_resources_remain_distinct(self):
        self.index.update({
            "variants/creality_fixture_0.4.inst.cfg": "d" * 64,
            "variants/creality_fixture_0.6.inst.cfg": "e" * 64,
            "quality/prusa_fixture/normal.inst.cfg": "f" * 64,
            "materials/GenericABS.xml.fdm_material": "1" * 64,
        })
        self.assertEqual(self.search(kind="instances", query="creality_fixture")["total"], 2)
        self.assertEqual(self.search(kind="instances", query="prusa_fixture")["total"], 1)
        self.assertEqual(self.search(kind="materials", query="ABS")["total"], 1)
        self.assertEqual(self.search(kind="materials", query="creality_fixture")["total"], 0)

    def test_oversized_definition_rejected_even_with_matching_digest(self):
        path = self.definitions / "oversized.def.json"
        raw = b'{"version":2,"name":"Oversized"}' + b" " * (1024 * 1024)
        path.write_bytes(raw)
        self.index["definitions/oversized.def.json"] = sha256(raw).hexdigest()
        with self.assertRaisesRegex(WorkerError, "not source-bound"):
            self.search()

    def test_definition_is_parsed_from_single_verified_read(self):
        with patch.object(Path, "read_text", side_effect=AssertionError("Unexpected second read")):
            result = self.search(query="Original")
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["items"][0]["name"], "Original printer")
