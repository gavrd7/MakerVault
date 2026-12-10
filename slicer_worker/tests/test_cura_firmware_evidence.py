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
            deposition = {}

            def observe(line, tool):
                deposition.setdefault(tool, [line, line])[1] = line

            inspect_cura_gcode_tools(path, _observe_deposition_line=observe)
        return firmware_facts(raw, deposition_by_tool=deposition)["lifecycle"]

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
        self.assertEqual(result["hotend_wait_targets_before_deposition_c"], {0: [200.0], 1: [150.0]})
        self.assertEqual(result["bed_wait_targets_before_deposition_c"], [60.0])
        self.assertEqual(result["last_commanded_hotend_targets_c"], {0: 0.0, 1: 0.0})
        self.assertEqual(result["hotend_off_after_deposition_tools"], [0])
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

    def test_zero_targets_without_post_deposition_shutdown_are_not_a_shutdown_witness(self):
        result = self.lifecycle(b"G28\nM109 R195\nM190 R55\nM104 S0\nM140 S0\nG1 X1 Y1 E1\nM107\n")
        self.assertEqual(result["hotend_wait_targets_before_deposition_c"], {0: [195.0]})
        self.assertEqual(result["bed_wait_targets_before_deposition_c"], [55.0])
        self.assertEqual(result["hotend_state_at_first_deposition_by_tool"], {
            0: {"commanded_target_c": 0, "waited_for_current_target": False},
        })
        self.assertEqual(result["bed_state_at_first_deposition"], {
            "commanded_target_c": 0, "waited_for_current_target": False,
        })
        self.assertEqual(result["last_commanded_hotend_targets_c"], {0: 0.0})
        self.assertEqual(result["hotend_off_after_deposition_tools"], [])
        self.assertFalse(result["bed_off_after_deposition"])

    def test_wait_is_bound_to_current_target_and_each_tools_deposition(self):
        result = self.lifecycle(
            b"M109 S200\nM104 S200\nM109 T1 S150\nM104 T1 S180\n"
            b"M190 S60\nM140 S65\nM140 S60\nG1 X1 Y1 E1\n"
            b"M109 T1 R180\nT1\nG1 X2 Y1 E2\n"
        )
        self.assertEqual(result["hotend_wait_targets_before_deposition_c"], {0: [200], 1: [150]})
        self.assertEqual(result["hotend_state_at_first_deposition_by_tool"], {
            0: {"commanded_target_c": 200, "waited_for_current_target": True},
            1: {"commanded_target_c": 180, "waited_for_current_target": True},
        })
        self.assertEqual(result["bed_state_at_first_deposition"], {
            "commanded_target_c": 60, "waited_for_current_target": False,
        })

    def test_does_not_fill_in_missing_heat_commands(self):
        result = self.lifecycle(b"G1 X1 Y1 E1\n")
        missing = {"commanded_target_c": None, "waited_for_current_target": False}
        self.assertEqual(result["hotend_state_at_first_deposition_by_tool"], {0: missing})
        self.assertEqual(result["bed_state_at_first_deposition"], missing)

    def test_firmware_macros_are_not_assumed_to_home_or_heat(self):
        result = self.lifecycle(
            b"M190 S60\nM109 S195\nM140 S0\nM104 S0\n; PRINT_START\n"
            b"START_PRINT EXTRUDER_TEMP=195 BED_TEMP=60\nG1 X1 Y1 E1\n"
            b"END_PRINT\n; PRINT_END\n"
        )
        self.assertEqual(result["firmware_macros_before_deposition"], ["START_PRINT"])
        self.assertEqual(result["firmware_macros_after_deposition"], ["END_PRINT"])
        self.assertEqual(result["startup_before_deposition"], [])
        self.assertEqual(result["hotend_state_at_first_deposition_by_tool"], {
            0: {"commanded_target_c": 0, "waited_for_current_target": False},
        })

    def test_a_tool_can_finish_and_shut_down_while_another_keeps_depositing(self):
        result = self.lifecycle(
            b"G28\nM109 S200\nM109 T1 S150\nT1\nG1 X1 Y1 E1\n"
            b"M104 T1 S0\nT0\nG1 X2 Y1 E1\nM104 S0\nM140 S0\n"
        )
        self.assertEqual(result["hotend_off_after_deposition_tools"], [0, 1])
        off_t1 = result["first_hotend_off_after_deposition_lines_by_tool"][1]
        self.assertLess(result["xy_deposition_lines_by_tool"][1][1], off_t1)
        self.assertLess(off_t1, result["last_xy_deposition_line"])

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
