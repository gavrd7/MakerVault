import json
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from core.slicer_native_overrides import apply_orca_job_overrides, ORCA_PLATES
from core.slicer_plate_types import (inspect_native_plates, effective_orca_plate, native_plate_key,
                                     inspect_engine_plates, apply_creality_plate)


class NativeSlicerPlateAndColourTests(SimpleTestCase):
    def setUp(self):
        self.temperatures = {
            "cool_plate_temp": ["35"],
            "eng_plate_temp": ["65"],
            "hot_plate_temp": ["70"],
            "textured_plate_temp": ["65"],
            "textured_cool_plate_temp": ["45"],
            "supertack_plate_temp": ["50"],
        }

    def test_explicit_plate_selects_matching_native_temperature_without_changing_source(self):
        process = json.dumps({"name": "K2 0.20", "layer_height": "0.2"}).encode()
        filament = json.dumps({"name":"PLA", **self.temperatures}).encode()
        for plate_type, native_name in ORCA_PLATES.items():
            if native_name is None:
                continue
            with self.subTest(plate_type=plate_type):
                p, f = apply_orca_job_overrides(process, filament, plate_type, [])
                result = json.loads(p)
                self.assertEqual(result["curr_bed_type"], native_name)
                self.assertEqual(json.loads(f)["cool_plate_temp"], ["35"])
                self.assertEqual(json.loads(f)["textured_plate_temp"], ["65"])
        self.assertNotIn("curr_bed_type", json.loads(process))

    def test_native_machine_model_default_wins_over_stale_process_cool_plate(self):
        process = json.dumps({"name":"Standard",
                              "curr_bed_type":"Cool Plate"}).encode()
        filament = json.dumps(self.temperatures).encode()
        with patch("core.slicer_native_overrides.effective_orca_plate",
                   return_value="textured_pei") as resolved:
            p, _ = apply_orca_job_overrides(process, filament, "default", [],
                                            printer_profile=SimpleNamespace(pk="machine"))
        self.assertEqual(json.loads(p)["curr_bed_type"], "Textured PEI Plate")
        resolved.assert_called_once()

    def test_real_native_k2_machine_model_default_is_textured_pei(self):
        source=SimpleNamespace(
            engine="orcaslicer", engine_version="2.5.0",
            provenance=("OrcaSlicer/OrcaSlicer@v2.5.0/Creality/"
                        "machine/Creality K2 0.4 nozzle.json"),
        )
        with patch("core.slicer_plate_types.resolved_native_profile",
                   return_value=b'{"printer_model":"Creality K2","support_multi_bed_types":"1"}'), \
             patch("core.slicer_plate_types._official_machine_model",
                   return_value={"type":"machine_model","name":"Creality K2",
                                 "default_bed_type":"Textured PEI Plate"}) as fetch:
            metadata=inspect_native_plates(source)
            resolved=effective_orca_plate("default", {"curr_bed_type":"Cool Plate"}, source)
        self.assertEqual(metadata["default"],"textured_pei")
        self.assertIn("textured_pei",metadata["supported"])
        self.assertEqual(resolved,"textured_pei")
        self.assertGreaterEqual(fetch.call_count,1)

    @patch("core.slicer_plate_types._official_machine_model")
    @patch("core.slicer_plate_types.resolved_native_profile")
    def test_exact_catalogue_model_metadata_and_explicit_preset_precedence(self, resolved, lookup):
        resolved.return_value = b'{"printer_model":"Creality K2","support_multi_bed_types":"1"}'
        lookup.return_value = {"default_bed_type": "Textured PEI Plate"}
        machine = SimpleNamespace(
            engine="orcaslicer", engine_version="2.5.3",
            provenance=("OrcaSlicer/OrcaSlicer@40c05129f566f3aef354ef4f9a6b3761fc678365"
                        "/Creality/machine/Creality K2 0.4 nozzle.json"),
        )
        self.assertEqual(inspect_engine_plates(machine)["default"], "textured_pei")
        lookup.assert_called_once_with(
            "OrcaSlicer/OrcaSlicer", "40c05129f566f3aef354ef4f9a6b3761fc678365",
            "Creality", "Creality K2",
        )
        lookup.reset_mock()
        machine.provenance = machine.provenance.replace("40c05129f566f3aef354ef4f9a6b3761fc678365", "v2.5.0")
        self.assertIsNone(inspect_engine_plates(machine)["default"])
        lookup.assert_not_called()
        resolved.return_value = b'{"default_bed_type":["High Temp Plate"],"printer_model":"Creality K2"}'
        self.assertEqual(inspect_engine_plates(machine)["supported"], ["high_temp"])
        lookup.assert_not_called()

    @patch("core.slicer_plate_types._official_machine_model")
    @patch("core.slicer_plate_types.resolved_native_profile")
    def test_model_defaults_can_differ_for_same_printer_across_engines(self, resolved, lookup):
        # Minimal bed fields from each exact upstream machine-model record.
        cases = [
            ("orcaslicer", "2.5.3", "OrcaSlicer/OrcaSlicer",
             "40c05129f566f3aef354ef4f9a6b3761fc678365",
             "Creality", "Creality K2", "Textured PEI Plate", "textured_pei"),
            ("crealityprint", "7.3.1", "CrealityOfficial/CrealityPrint",
             "v7.3.1", "Creality", "Creality K2", "Cool Plate", "cool"),
            ("bambustudio", "02.09.01.70", "bambulab/BambuStudio",
             "v02.09.01.70", "BBL", "Bambu Lab X1 Carbon", "Textured PEI Plate", "textured_pei"),
        ]
        for engine, version, repo, ref, vendor, model, native, key in cases:
            with self.subTest(engine=engine):
                machine = SimpleNamespace(
                    engine=engine, engine_version=version,
                    provenance=f"{repo}@{ref}/{vendor}/machine/{model} 0.4 nozzle.json",
                )
                resolved.return_value = json.dumps({"printer_model": model}).encode()
                lookup.return_value = {"default_bed_type": native}
                self.assertEqual(inspect_engine_plates(machine)["default"], key)
                lookup.assert_called_with(repo, ref, vendor, model)

    @patch("core.slicer_plate_types.resolved_native_profile")
    def test_orca_family_manual_selection_cannot_override_declared_exclusion(self, resolved):
        resolved.return_value = b'{"not_support_bed_types":["Cool Plate"]}'
        machine = SimpleNamespace(engine="anycubicslicernext", provenance="")
        self.assertEqual(effective_orca_plate("textured_pei", {}, machine), "textured_pei")
        with self.assertRaisesRegex(ValueError, "not supported"):
            effective_orca_plate("cool", {}, machine)
        with self.assertRaisesRegex(ValueError, "not supported"):
            effective_orca_plate("default", {"curr_bed_type":"Cool Plate"}, machine)

    def test_numeric_native_default_and_excluded_bed_types(self):
        self.assertEqual(native_plate_key("4"), "textured_pei")
        self.assertEqual(native_plate_key(4), "textured_pei")
        self.assertIsNone(native_plate_key("0"))
        source=SimpleNamespace(engine="orcaslicer", engine_version="2.5.0", provenance="")
        with patch("core.slicer_plate_types.resolved_native_profile",
                   return_value=b'{"default_bed_type":"4","support_multi_bed_types":"1","not_support_bed_types":[1,2]}'):
            metadata=inspect_native_plates(source)
        self.assertEqual(metadata["default"], "textured_pei")
        self.assertNotIn("cool", metadata["supported"])
        self.assertNotIn("engineering", metadata["supported"])
        self.assertIn("textured_pei", metadata["supported"])

    def test_single_model_selected_white_is_sent_to_native_filament(self):
        process = b'{"name":"Standard"}'
        filament = json.dumps({"default_filament_colour":["#F2754E"],
                               **self.temperatures}).encode()
        p, f = apply_orca_job_overrides(process, filament, "textured_pei", [
            {"asset_id": "1", "color": "#ffffff"},
        ])
        self.assertEqual(json.loads(p)["curr_bed_type"], "Textured PEI Plate")
        self.assertEqual(json.loads(p)["filament_colour"], ["#FFFFFF"])
        self.assertEqual(json.loads(f)["default_filament_colour"], ["#FFFFFF"])

    def test_selective_fuzzy_skin_activates_painted_only_on_job_copy(self):
        process=json.dumps({"name":"Standard","fuzzy_skin":"disabled_fuzzy",
                            "fuzzy_skin_thickness":"0.25",
                            "fuzzy_skin_point_distance":"0.7"}).encode()
        filament=json.dumps(self.temperatures).encode()
        model={"fuzzy_skin_paint":{"version":2,"regions":[{"slot":0}]}}
        selected,_=apply_orca_job_overrides(process,filament,"textured_pei",[model])
        native=json.loads(selected)
        self.assertEqual(native["fuzzy_skin"],"none")
        self.assertEqual(native["fuzzy_skin_thickness"],"0.25")
        self.assertEqual(native["fuzzy_skin_point_distance"],"0.7")
        self.assertEqual(json.loads(process)["fuzzy_skin"],"disabled_fuzzy")
        regular,_=apply_orca_job_overrides(process,filament,"textured_pei",[{}])
        self.assertEqual(json.loads(regular)["fuzzy_skin"],"disabled_fuzzy")
        # No paint: the explicitly selected Off state is retained.
        # A painted region: a job-only override must activate Painted only.
        for selected_mode in ("disabled_fuzzy", "external", "all"):
            baseline=json.dumps({"fuzzy_skin":selected_mode}).encode()
            painted,_=apply_orca_job_overrides(baseline,filament,"textured_pei",[model])
            plain,_=apply_orca_job_overrides(baseline,filament,"textured_pei",[{}])
            self.assertEqual(json.loads(painted)["fuzzy_skin"],"none")
            self.assertEqual(json.loads(plain)["fuzzy_skin"],selected_mode)

    def test_multiple_colours_do_not_invent_multimaterial_mappings(self):
        p, f = apply_orca_job_overrides(
            b'{"name":"Standard","curr_bed_type":"Textured PEI Plate"}',
            json.dumps({"default_filament_colour":["#F2754E"],
                        **self.temperatures}).encode(),
            "default",
            [{"color": "#FFFFFF"}, {"color": "#000000"}],
        )
        self.assertNotIn("filament_colour", json.loads(p))
        self.assertEqual(json.loads(f)["default_filament_colour"], ["#F2754E"])

    def test_unknown_native_default_and_missing_selected_plate_heater_fail_closed(self):
        with self.assertRaisesRegex(ValueError,"default build plate is unknown"):
            apply_orca_job_overrides(b'{"name":"Standard"}',
                json.dumps(self.temperatures).encode(), "default", [])
        with self.assertRaisesRegex(ValueError,"does not declare a temperature"):
            apply_orca_job_overrides(b'{"name":"Standard"}',
                b'{"cool_plate_temp":["35"]}', "textured_pei", [])
        with self.assertRaisesRegex(ValueError,"plate"):
            apply_orca_job_overrides(b"{}", b"{}", "unknown", [])
        with self.assertRaises(ValueError):
            apply_orca_job_overrides(b"[]", b"{}", "cool", [])

class CrealityNativePlateTests(SimpleTestCase):
    def setUp(self):
        self.machine = SimpleNamespace(
            engine="crealityprint", engine_version="7.3.1", provenance=""
        )
        self.process = b'{"name":"0.20 Standard","curr_bed_type":"Cool Plate"}'
        self.filament = b'{"cool_plate_temp":["35"],"textured_plate_temp":["60"],"hot_plate_temp":["70"]}'

    def test_creality_731_native_options_respect_exclusions(self):
        with patch("core.slicer_plate_types.resolved_native_profile",
                   return_value=b'{"printer_model":"K1","not_support_bed_types":["Cool Plate"]}'):
            options = inspect_engine_plates(self.machine)
        self.assertNotIn("cool", options["supported"])
        self.assertIn("textured_pei", options["supported"])

    def test_creality_selected_plate_is_written_to_process_copy(self):
        with patch("core.slicer_plate_types.resolved_native_profile",
                   return_value=b'{"printer_model":"K1"}'):
            process, filament = apply_creality_plate(
                self.process, self.filament, "textured_pei", self.machine)
        self.assertEqual(json.loads(process)["curr_bed_type"], "Textured PEI Plate")
        self.assertEqual(filament, self.filament)
        self.assertEqual(json.loads(self.process)["curr_bed_type"], "Cool Plate")

    def test_creality_missing_bed_temperature_fails_closed(self):
        with patch("core.slicer_plate_types.resolved_native_profile",
                   return_value=b'{"printer_model":"K1"}'):
            with self.assertRaisesRegex(ValueError, "does not declare a temperature"):
                apply_creality_plate(self.process, b'{"cool_plate_temp":["35"]}',
                                     "textured_pei", self.machine)

    def test_creality_default_keeps_unchanged_unknown_native_selection(self):
        process = b'{"name":"Standard"}'
        result, _ = apply_creality_plate(process, self.filament, "default")
        self.assertNotIn("curr_bed_type", json.loads(result))

    def test_creality_explicit_restriction_rejects_override(self):
        with patch("core.slicer_plate_types.resolved_native_profile",
                   return_value=b'{"support_multi_bed_types":"0"}'):
            with self.assertRaisesRegex(ValueError, "excluded"):
                apply_creality_plate(self.process, self.filament,
                                     "textured_pei", self.machine)
