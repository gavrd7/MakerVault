import unittest

from slicer_worker.cura_official_profiles import _material_label


class CuraOfficialProfileLabelTests(unittest.TestCase):
    def material(self, properties):
        return (f'<fdmmaterial xmlns="http://www.ultimaker.com/material">'
                f'<metadata><name><brand>Generic</brand><material>PLA</material></name></metadata>'
                f'<properties>{properties}</properties></fdmmaterial>').encode()

    def test_signed_materials_with_the_same_name_show_distinct_filament_diameters(self):
        for diameter in ("1.75", "2.85"):
            self.assertEqual(_material_label(self.material(f"<diameter>{diameter}</diameter>"), "pla"),
                             (f"Generic PLA ({diameter} mm filament)", "Generic"))

    def test_missing_or_ambiguous_diameter_is_not_inferred(self):
        for properties in ("", "<diameter>1.75</diameter><diameter>2.85</diameter>",
                           "<diameter>nan</diameter>", "<diameter>0.4</diameter>"):
            self.assertEqual(_material_label(self.material(properties), "generic_pla_175"),
                             ("Generic PLA", "Generic"))
