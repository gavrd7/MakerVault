from unittest import TestCase

from core.slicer_cura_gcode_metadata import CuraGcodeHeader, native_cura_material_estimates


class CuraVolumetricTests(TestCase):
    def test_signed_5141_marlin_volumetric_header(self):
        header = CuraGcodeHeader()
        for line in (";FLAVOR:Marlin(Volumetric)", ";TIME:1319",
                     ";Filament used: 3309.86mm3", ";Generated with Cura_SteamEngine 5.14.1"):
            header.feed(line)
        self.assertEqual(header.estimates(), {"estimated_time_seconds": 1319, "filament_cm3": 3.31})
        self.assertEqual(header.estimates({0: {"diameter_mm": 2.85, "density_g_cm3": 1.24}}),
                         {"estimated_time_seconds": 1319, "filament_cm3": 3.31,
                          "filament_mm": 518.84, "filament_g": 4.1})

    def test_unused_first_tool_preserves_second_material_index(self):
        raw = b";Generated with Cura_SteamEngine 5.14.1\n;Filament used: 0mm3, 2405.28mm3\n"
        self.assertEqual(native_cura_material_estimates(raw, {1: {"diameter_mm": 1.75, "density_g_cm3": 1.24}}),
                         {"filament_mm": 1000.0, "filament_cm3": 2.41, "filament_g": 2.98})

    def test_reject_ambiguous_or_unbounded_consumption(self):
        for value in ("1m, 1000mm3", "1e+26mm3", "1000mm3\n;Filament used: 2m",
                      "2m\n;Filament used: 1000mm3", "1000mm3\n;EXTRUDER_TRAIN.1.MATERIAL.VOLUME_USED:100",
                      "1000mm3\n;Filament used: 2000mm3", ", ".join(["1000mm3"] * 17)):
            with self.subTest(value=value):
                raw = f";Generated with Cura_SteamEngine 5.14.1\n;Filament used: {value}\n"
                self.assertEqual(native_cura_material_estimates(raw.encode(), {}), {})
