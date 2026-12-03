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
