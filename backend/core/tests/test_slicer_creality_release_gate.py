"""Only explicitly selected native Creality CFS presets can pass the offline gate."""
import json
from django.test import SimpleTestCase

from core.slicer_creality_release_gate import (
    CrealityCfsGateError, selected_creality_multicolor_capability,
    audit_creality_multicolor_gcode,
)


class CrealityReleaseGateTests(SimpleTestCase):
    def test_stock_machine_remains_disabled_without_opt_in(self):
        for config in ({}, {"multicolor_method": "0"},
                       {"multicolor_method": 0},
                       {"multicolor_method": False}):
            with self.subTest(config=config):
                self.assertFalse(selected_creality_multicolor_capability(
                    json.dumps(config).encode()))
        for config in ({"multicolor_method": "1"}, {"multicolor_method": 1},
                       {"multicolor_method": True}):
            self.assertTrue(selected_creality_multicolor_capability(
                json.dumps(config).encode()))
        for invalid in ({"multicolor_method": 1.0},
                        {"multicolor_method": "yes"},
                        {"multicolor_method": []}):
            with self.subTest(config=invalid), self.assertRaises(
                    CrealityCfsGateError):
                selected_creality_multicolor_capability(
                    json.dumps(invalid).encode())

    def test_real_native_sections_required_but_not_printer_approval(self):
        valid = (
            b"M83\nT0\nT1\nM8200 P0\n"
            b"; FLUSH_START\nG1 E10 F600\n; FLUSH_END\n"
        )
        report = audit_creality_multicolor_gcode(valid)
        self.assertTrue(report["offline_native_purge_observed"])
        self.assertFalse(report["printer_submission_approved"])
        self.assertEqual(report["balanced_flush_sections"], 1)
        for rejected in (
                b"M83\nT0\nT1\n",
                valid.replace(b"M8200 P0\n", b""),
                valid.replace(b"; FLUSH_END\n", b""),
                valid.replace(b"M83\n", b"M82\n"),
                valid.replace(b"G1 E10 F600\n", b"G1 X2 E10\n"),
                valid.replace(b"; FLUSH_END\n", b"; FLUSH_START\n"),
                b"",
        ):
            with self.subTest(payload=rejected), self.assertRaises(
                    CrealityCfsGateError):
                audit_creality_multicolor_gcode(rejected)

    def test_no_ambiguous_or_absolute_approvals(self):
        gcode = (
            b"M83\nT0\nT1\nM8200 P0\n; FLUSH_START\n"
            b"M82\nG1 E10\n; FLUSH_END\n"
        )
        with self.assertRaises(CrealityCfsGateError):
            audit_creality_multicolor_gcode(gcode)

    def test_two_material_encoder_checks_native_nozzles_not_printer_names(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from core.slicer_multimaterial_execution import (
            _require_creality_two_material_single_nozzle)
        from core.slicer_material_routing import MaterialRoutingError
        job = SimpleNamespace(printer_profile=SimpleNamespace(name="any printer"))
        with patch("core.slicer_native_resolution.resolved_native_profile",
                   return_value=json.dumps({
                       "name": "Non-K2 native single-nozzle machine",
                       "nozzle_diameter": ["0.4"]}).encode()):
            self.assertIsNone(_require_creality_two_material_single_nozzle(
                job, "single_nozzle_changer"))
            with self.assertRaises(MaterialRoutingError):
                _require_creality_two_material_single_nozzle(
                    job, "independent_toolheads")
        for nozzle_set in (["0.4", "0.4"], [], ["invalid"]):
            with self.subTest(nozzle_set=nozzle_set), patch(
                    "core.slicer_native_resolution.resolved_native_profile",
                    return_value=json.dumps({
                        "nozzle_diameter": nozzle_set}).encode()):
                with self.assertRaises(MaterialRoutingError):
                    _require_creality_two_material_single_nozzle(
                        job, "single_nozzle_changer")


class CrealityExpandedEvidenceTests(SimpleTestCase):
    @staticmethod
    def legacy_output():
        out = ["; EXECUTABLE_BLOCK_START", "G90", "M83", "T0"]
        for tool in (1, 2, 3, 0):
            out.extend(("; CP TOOLCHANGE START", "G1 X0 Y140 F30000", f"T{tool}",
                        "G1 X200 Y200 F30000", "; CP TOOLCHANGE WIPE", "G1 X210 E1",
                        "; WIPE_TOWER_END", "G92 E0", "; CP TOOLCHANGE END"))
        out.extend(("; CP TOOLCHANGE START", "G1 X200 Y200 F30000", "G4 S0",
                    "G92 E0", "; CP TOOLCHANGE END", "END_PRINT", "; EXECUTABLE_BLOCK_END"))
        return "\n".join(out).encode()

    def test_legacy_requires_advancing_deposition_on_every_transition(self):
        from core.slicer_creality_release_gate import audit_legacy_k2_purge

        output = self.legacy_output()
        report = audit_legacy_k2_purge(output)
        self.assertEqual(report["balanced_legacy_sections"], 4)
        self.assertFalse(report["printer_submission_approved"])
        with self.assertRaises(CrealityCfsGateError):
            audit_creality_multicolor_gcode(output)
        for before, after in (
                (b"G1 X210 E1", b"G1 X200 E1"),  # A nonmoving extruder is not tower deposition.
                (b"G1 X210 E1", b"G1 X210 E-1"),
                (b"M83", b"M82"),
                (b"G90", b"G91"),
                (b"T1", b"T0"),
                (b"T1", b"T1\nM8200 P S1"),
                (b"; CP TOOLCHANGE WIPE", b"; wrong ordering"),
                (b"G4 S0", b"G1 X300 E10"),
                (b"; EXECUTABLE_BLOCK_END", b""),
                (b"END_PRINT", b"unknown end macro"),
        ):
            with self.subTest(before=before, after=after), self.assertRaises(CrealityCfsGateError):
                audit_legacy_k2_purge(output.replace(before, after, 1))

    def test_native_interlayer_wipe_is_not_counted_as_a_tool_change(self):
        from core.slicer_creality_release_gate import audit_legacy_k2_purge

        marker = b"; CP TOOLCHANGE START"
        block = (b";TYPE:Prime tower\n;WIDTH:0.5\n; WIPE_TOWER_START\n"
                 b"; CP EXTRA INTERLAYER WIPE\n; CP TOOLCHANGE WIPE\n;WIDTH:0.5\n"
                 b"G1 X202 Y200 F1200\nM73 P83 R7\nG1 X210 E1\n; WIPE_TOWER_END\n")
        raw = self.legacy_output().replace(marker, block + marker, 1)
        report = audit_legacy_k2_purge(raw)
        self.assertEqual(report["balanced_legacy_sections"], 4)
        self.assertEqual(report["interlayer_wipe_sections"], 1)
        self.assertFalse(report["printer_submission_approved"])
        for invalid in (
            block.replace(b"; CP EXTRA INTERLAYER WIPE\n", b""),
            block.replace(b"; WIPE_TOWER_START\n", b""),
            block.replace(b";TYPE:Prime tower", b";TYPE:Outer wall"),
            block.replace(b"G1 X210 E1", b"T2\nG1 X210 E1"),
            block.replace(b"G1 X210 E1", b"G1 X210 E-1"),
            block.replace(b"G1 X210 E1", b"G1 X202 E1"),
            block.replace(b"G1 X210 E1", b"G91\nG1 X210 E1"),
            block.replace(b"G1 X210 E1", b"G1 X210 Z1 E1"),
            block.replace(b"M73 P83 R7", b"M73 P83 R7 Z1"),
            block.replace(b"; WIPE_TOWER_END\n", b""),
        ):
            with self.subTest(block=invalid), self.assertRaises(CrealityCfsGateError):
                audit_legacy_k2_purge(raw.replace(block, invalid, 1))

    def test_extra_wipe_cannot_replace_an_expected_real_tool_change(self):
        from core.slicer_creality_release_gate import audit_legacy_k2_purge

        raw = self.legacy_output().replace(b"T2\n", b"", 1)
        with self.assertRaises(CrealityCfsGateError):
            audit_legacy_k2_purge(raw)

    def test_machine_name_cannot_confer_expanded_qualification(self):
        from core.slicer_creality_expanded import expanded_creality_policy

        machine = {
            "name": "Creality K2 Plus 0.4 nozzle", "printer_model": "Creality K2 Plus",
            "nozzle_diameter": ["0.4"], "printable_area": "0x0,350x0,350x350,0x350",
            "bed_exclude_area": "0x0", "gcode_flavor": "klipper", "multicolor_method": "1",
        }
        with self.assertRaisesRegex(CrealityCfsGateError, "not the qualified stock macros"):
            expanded_creality_policy(machine, version="7.3.1", count=4, width=350, depth=350)
        for version, count, width in (("99.0.0", 4, 350), ("7.3.1", 5, 350),
                                       ("7.3.1", 4, 360)):
            with self.subTest(version=version, count=count, width=width), self.assertRaises(CrealityCfsGateError):
                expanded_creality_policy(machine, version=version, count=count, width=width, depth=350)
