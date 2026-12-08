"""Firmware-facing Cura observations are independent of preview comments."""
import unittest

from scripts.check_cura_firmware_evidence import firmware_facts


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

    def test_fails_on_unresolved_executable_placeholders_and_ambiguous_headers(self):
        for command in (b"M109 S{material_print_temperature}", b"M190 S[bed_temperature]"):
            with self.subTest(command=command), self.assertRaisesRegex(ValueError, "placeholder"):
                firmware_facts(self.header + command)
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            firmware_facts(self.header + b";FLAVOR:Griffin\n")


if __name__ == "__main__":
    unittest.main()
