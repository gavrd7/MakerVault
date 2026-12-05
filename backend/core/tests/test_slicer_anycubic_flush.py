"""Do not misrepresent ignored manual directional purge settings as effective."""
from unittest import TestCase

from core.slicer_anycubic_flush import validate_anycubic_flush_overrides


class AnycubicManualFlushAdmissionTests(TestCase):
    def test_anycubic_keeps_native_purge_but_refuses_unverified_overrides(self):
        self.assertIsNone(validate_anycubic_flush_overrides("anycubicslicernext", None))
        for settings in (
            {"multiplier": 1.5, "transitions": []},
            {"multiplier": None, "transitions": [
                {"from_slot_id": "one", "to_slot_id": "two", "volume_mm3": 260}]},
            {"multiplier": None, "transitions": [], "prime_tower": "disabled"},
            {},
        ):
            with self.subTest(settings=settings), self.assertRaisesRegex(
                    ValueError, "has not verified manual"):
                validate_anycubic_flush_overrides("anycubicslicernext", settings)

    def test_other_engines_keep_their_independent_verified_flush_adapters(self):
        requested = {"multiplier": 1.2}
        for engine in ("orcaslicer", "crealityprint", "bambustudio",
                       "prusaslicer", "snapmakerorca", "elegooslicer"):
            with self.subTest(engine=engine):
                self.assertIsNone(
                    validate_anycubic_flush_overrides(engine, requested))

    def test_qualified_tower_request_translates_logical_order_not_slot_order(self):
        from unittest.mock import patch
        from core.slicer_anycubic_flush import native_tower_request
        settings = {"multiplier": 1, "prime_tower": "enabled", "transitions": [
            {"from_slot_id": "left", "to_slot_id": "right", "volume_mm3": 80},
            {"from_slot_id": "right", "to_slot_id": "left", "volume_mm3": 260}]}
        objects = [{"material_slot": {"slot_id": slot}} for slot in ("left", "right")]
        with patch("core.slicer_native_version_qualification.anycubic_tower_flush_qualified", return_value=True):
            self.assertEqual(validate_anycubic_flush_overrides(
                "anycubicslicernext", settings, version="2.0.0.7", objects=objects),
                {"forward": 80, "reverse": 260, "multiplier": 1})
            with self.assertRaises(ValueError):
                validate_anycubic_flush_overrides("anycubicslicernext", settings,
                    version="2.0.0.7", objects=[{**objects[0], "process_overrides":{"x":1}}, objects[1]])
        self.assertEqual(native_tower_request(settings, {"left": 1, "right": 0}),
                         {"forward": 260, "reverse": 80, "multiplier": 1})
        for invalid in ({**settings, "multiplier": .5}, {**settings, "transitions": settings["transitions"][:1]},
                        {**settings, "prime_tower": "native"}):
            with self.assertRaises(ValueError):
                native_tower_request(invalid, {"left": 0, "right": 1})
