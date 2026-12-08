"""Firmware-facing Cura observations are independent of preview comments."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scripts.check_cura_firmware_evidence import firmware_facts
from slicer_worker.cura_toolpath_audit import inspect_cura_gcode_tools


class CuraFirmwareFactsTests(unittest.TestCase):
    header = b";FLAVOR:Marlin\n;TARGET_MACHINE.NAME:Creality Ender-3\n"

    def test_comments_do_not_satisfy_cancellation_or_startup(self):
        report = firmware_facts(self.header + b"; M486 S0\n;MESH:input\n;G280 S1\nG28 ; home\n")
        self.assertEqual(report["firmware_cancellation_commands"], {})
        self.assertEqual(report["startup_codes"], ["G28"])

    def test_counts_commands_and_keeps_griffin_fields_exact(self):
        report = firmware_facts(
            b";FLAVOR:Griffin\n;TARGET_MACHINE.NAME:Ultimaker S5\n"
            b";EXTRUDER_TRAIN.1.NOZZLE.NAME:unknown\nG280 S1\n"
            b"M486 S0\nEXCLUDE_OBJECT_START NAME=model\n"
        )
        self.assertEqual(report["firmware_cancellation_commands"], {"M486": 1, "EXCLUDE_OBJECT_START": 1})
        self.assertEqual(report["griffin_tool_headers"], {"1": {"NOZZLE.NAME": "unknown"}})

    def test_compact_numbered_and_checksummed_cancellation_commands(self):
        report = firmware_facts(
            self.header + b"M486S0\nN42 M486 S1*23\nN43M486S2*17\n"
            b"n44 exclude_object_end NAME=model*10\nM4860 S1\n;N45 M486S3\n"
        )
        self.assertEqual(report["firmware_cancellation_commands"], {
            "M486": 3, "EXCLUDE_OBJECT_END": 1,
        })

    def test_fails_on_unresolved_executable_placeholders_and_ambiguous_headers(self):
        for command in (b"M109 S{material_print_temperature}", b"M190 S[bed_temperature]"):
            with self.subTest(command=command), self.assertRaisesRegex(ValueError, "placeholder"):
                firmware_facts(self.header + command)
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            firmware_facts(self.header + b";FLAVOR:Griffin\n")

    def lifecycle(self, output):
        raw = self.header + output
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "witness.gcode"
            path.write_bytes(raw)
            deposition = []
            inspect_cura_gcode_tools(path, _observe_deposition_line=deposition.append)
        return firmware_facts(raw, deposition_span=[deposition[0], deposition[-1]] if deposition else [])["lifecycle"]

    def test_tracks_explicit_tool_heat_and_real_deposition_window(self):
        result = self.lifecycle(
            b"G28 ; home\nM190 S60\nM109 S200\nM109 T1 S150\n"
            b";TYPE:WALL-OUTER\nG1 X10 Y10 E0\nG1 X11 Y10 E0.3\n"
            b"M104 T1 S0\nG1 X12 Y10 E0.6\nG1 E0.4\n"
            b"M140 S0\nM107\nM104 S0\nM84 X Y E\n"
        )
        self.assertEqual(result["first_xy_deposition_line"], 9)
        self.assertEqual(result["last_xy_deposition_line"], 11)
        self.assertEqual(result["startup_before_deposition"], ["G28"])
        self.assertEqual(result["positive_hotend_wait_tools_before_deposition"], [0, 1])
        self.assertTrue(result["positive_bed_wait_before_deposition"])
        self.assertEqual(result["last_commanded_hotend_targets_c"], {0: 0.0, 1: 0.0})
        self.assertEqual(result["last_commanded_bed_target_c"], 0.0)
        self.assertTrue(result["bed_off_after_deposition"])
        self.assertTrue(result["fan_off_after_deposition"])
        self.assertTrue(result["motor_release_after_deposition"])

    def test_start_after_extrusion_and_shutdown_comments_do_not_qualify(self):
        result = self.lifecycle(
            b";G28\nM104 T1 S150\nG1 X11 Y10 E0.3\n"
            b"G28\nM190 S60\nM109 S210\n;M104 S0\n;M140 S0\n;M107\n;M84\n"
        )
        self.assertEqual(result["startup_before_deposition"], [])
        self.assertEqual(result["positive_hotend_wait_tools_before_deposition"], [])
        self.assertFalse(result["positive_bed_wait_before_deposition"])
        self.assertEqual(result["last_commanded_hotend_targets_c"], {0: 210.0, 1: 150.0})
        self.assertFalse(result["bed_off_after_deposition"])
        self.assertFalse(result["fan_off_after_deposition"])
        self.assertFalse(result["motor_release_after_deposition"])

    def test_later_heat_command_is_not_masked_by_earlier_shutdown(self):
        result = self.lifecycle(b"G1 X1 Y1 E1\nM104 S0\nM140 S0\nM107\nM104 S185\nM106 S100\n")
        self.assertEqual(result["last_commanded_hotend_targets_c"], {0: 185.0})
        self.assertFalse(result["fan_off_after_deposition"])

    def test_duplicate_tool_metadata_and_ambiguous_heaters_fail_closed(self):
        with self.assertRaisesRegex(ValueError, "Ambiguous Cura Griffin"):
            firmware_facts(self.header + b";EXTRUDER_TRAIN.0.NOZZLE.NAME:AA 0.4\n"
                           b";EXTRUDER_TRAIN.0.NOZZLE.NAME:unknown\n")
        for bad in (b"M104 T1 S0 S150", b"M104 T1.5 S0", b"M140 T1 S0", b"M104 SNaN"):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "[Hh]eater"):
                self.lifecycle(b"G1 X1 Y1 E1\n" + bad)
        with self.assertRaisesRegex(ValueError, "No observed Cura extrusion"):
            self.lifecycle(b";LAYER:0\nG1 X10 Y10\nG1 E1\n")


if __name__ == "__main__":
    unittest.main()
