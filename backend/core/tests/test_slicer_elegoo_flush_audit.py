"""Official CC2 M6211 native flushing proof uses actual firmware lengths."""
import json

from django.test import SimpleTestCase

from core.slicer_elegoo_flush_audit import audit_elegoo_native_flush_commands
from core.slicer_material_routing import MaterialRoutingError


def config():
    return json.dumps({
        "filament_diameter": ["1.75", "1.75"],
        "flush_multiplier": ["1"],
    }).encode()


def settings():
    return {
        "multiplier": 1.0, "prime_tower": "enabled",
        "transitions": [
            {"from_slot_id": "left", "to_slot_id": "right", "volume_mm3": 120},
            {"from_slot_id": "right", "to_slot_id": "left", "volume_mm3": 180},
        ],
    }


def gcode(length1="49.8902", length0="74.8353"):
    return (b"; Original Elegoo firmware toolchange commands\n"
            b"M6211 A1 L200 T0 Q210 R210 S210\n"
            b"M6211 T0 L0 M523 N523 Q210 R240 S210\n"
            + f"M6211 T1 L{length1} M523 N523 Q210 R240 S210\n".encode()
            + f"M6211 T0 L{length0} M523 N523 Q210 R240 S210\n".encode())


class NativeElegooFlushAuditTests(SimpleTestCase):
    def test_original_cc2_purge_lengths_match_requested_directions(self):
        proof = audit_elegoo_native_flush_commands(
            gcode(), config(), settings(),
            tool_bindings={"left": 0, "right": 1})
        self.assertTrue(proof["native_flush_request_verified"])
        self.assertTrue(all(x["observed"] for x in proof["observed_transitions"]))
        self.assertFalse(proof["printer_hardware_verified"])

    def test_mismatched_firmware_lengths_do_not_count_as_flushing(self):
        for raw in (gcode("8.31503", "12.4726"), gcode("49.8902", "2"),
                    b"M6211 T0 L0\nT1\nT0\n"):
            with self.subTest(raw=raw[:36]), self.assertRaises(MaterialRoutingError):
                audit_elegoo_native_flush_commands(
                    raw, config(), settings(),
                    tool_bindings={"left": 0, "right": 1})

    def test_non_owned_slots_and_bad_process_vectors_fail(self):
        for invalid in ({"left": 0}, {"left": [], "right": 1},
                        {"left": True, "right": 1}, {"left": 1, "right": 1}):
            with self.subTest(bindings=invalid), self.assertRaises(MaterialRoutingError):
                audit_elegoo_native_flush_commands(
                    gcode(), config(), settings(), tool_bindings=invalid)
        with self.assertRaises(MaterialRoutingError):
            audit_elegoo_native_flush_commands(
                gcode(), b'{"filament_diameter":["NaN","1.75"]}',
                settings(), tool_bindings={"left": 0, "right": 1})

    def test_vendor_purge_in_comment_or_wrong_tool_is_not_accepted(self):
        fake = (
            b"; M6211 T1 L49.8902\n"
            b"; M6211 T0 L74.8353\n"
            b"M6211 T1 L74.8353 M523 N523 ; copied wrong direction\n"
            b"M6211 T0 L49.8902 M523 N523\n"
        )
        with self.assertRaises(MaterialRoutingError):
            audit_elegoo_native_flush_commands(
                fake, config(), settings(),
                tool_bindings={"left": 0, "right": 1})

    def test_native_multiplier_applies_to_expected_firmware_lengths(self):
        cfg = json.dumps({"filament_diameter": ["1.75", "1.75"],
                          "flush_multiplier": ["2"]}).encode()
        proof = audit_elegoo_native_flush_commands(
            gcode("99.7804", "149.6706"), cfg, settings(),
            tool_bindings={"left": 0, "right": 1})
        self.assertTrue(proof["native_flush_request_verified"])

    def test_no_explicit_directions_do_not_invent_a_matrix(self):
        request = {"multiplier": 2, "transitions": [], "prime_tower": "native"}
        proof = audit_elegoo_native_flush_commands(
            gcode(), config(), request, tool_bindings={"left": 0, "right": 1})
        self.assertFalse(proof["native_flush_request_verified"])
