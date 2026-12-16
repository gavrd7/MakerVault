import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from slicer_worker.cura_profile_binding import (
    CuraExteriorSurfaceProfileError, CuraFilamentDiameterError, CuraPlateProcessProfileError, CuraInfillPatternProfileError, CuraIroningProfileError, CuraSeamProfileError, CuraTreeProfileError,
    _NOZZLE_INFILL_ANGLES, _NOZZLE_IRON_GRAPH, _NOZZLE_SEAM_GRAPH,
    _nozzle_exterior_settings, _nozzle_plate_motion, _nozzle_ironing_settings, _nozzle_seam_settings, _nozzle_surface_settings, nozzle_density_settings,
    _NOZZLE_ADHESION_GRAPH, _NOZZLE_SUPPORT_GRAPH, _NOZZLE_SURFACE_ALIASES,
    _NOZZLE_TREE_GRAPH, _NOZZLE_RAFT_GRAPH, _nozzle_raft_settings, _qualified_nozzle_tree,
    _hotend_targets, bind_signed_cura_profiles,
)
from slicer_worker.cura_runner import _checked_literal
from slicer_worker.cura_resource_manifest import create_cura_resource_manifest
from slicer_worker import cura_qualified_runner, cura_acceptance
from slicer_worker.runner import WorkerError

QUALITY = "quality/test/super.inst.cfg"
MATERIAL = "materials/pla.xml.fdm_material"
NATIVE = {
    "material_diameter": {"type": "float", "default_value": 1.75},
    "material_print_temperature_layer_0": {"value": "material_print_temperature"},
    "material_initial_print_temperature": {"value": "max(-273.15, material_print_temperature - 10)"},
    "material_final_print_temperature": {"value": "max(-273.15, material_print_temperature - 15)"},
    "cool_min_temperature": {"value": "material_print_temperature"},
    "material_bed_temperature_layer_0": {"value": "resolveOrValue('material_bed_temperature')"},
}


class CuraProfileBindingTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Path(temp.name) / "cura-versions"
        self.root = self.store / "5.14.0" / "5.14.0"
        self.root.mkdir(parents=True)
        self.write("definitions/fdmprinter.def.json", {
            "version": 2, "name": "Base", "settings": NATIVE,
        })
        self.write("definitions/model.def.json", {
            "version": 2, "name": "Machine", "inherits": "fdmprinter",
            "metadata": {"manufacturer": "Maker", "visible": True,
                         "machine_extruder_trains": {"0": "train"}},
        })
        self.write("extruders/train.def.json", {
            "version": 2, "name": "Tool", "settings": {"material_diameter": NATIVE["material_diameter"]},
        })
        self.write(QUALITY, """[general]
name = Super
definition = model
[metadata]
type = quality
global_quality = true
[values]
layer_height = 0.12
wall_line_count = 3
support_enable = false
top_bottom_thickness = =layer_height*5
""")
        self.write(MATERIAL, """<fdmmaterial xmlns="http://www.ultimaker.com/material">
<metadata><GUID>test-pla</GUID></metadata><properties><diameter>1.75</diameter></properties>
<settings><setting key="print temperature">198</setting>
<setting key="heated bed temperature">62</setting>
<machine><machine_identifier manufacturer="Maker" product="Machine"/>
<setting key="print temperature">201</setting></machine>
</settings></fdmmaterial>
""")
        self.seal()

    def write(self, relative, raw):
        p = self.root / "resources" / relative
        p.parent.mkdir(exist_ok=True, parents=True)
        p.write_text(json.dumps(raw) if isinstance(raw, dict) else raw)
        return p

    def seal(self):
        (self.root / "resource-manifest.json").unlink(missing_ok=True)
        create_cura_resource_manifest(self.root, self.root.name)

    def bind(self, **kwargs):
        supplied = {"quality_path": QUALITY, "material_paths": {0: MATERIAL}, **kwargs}
        return bind_signed_cura_profiles(self.root, self.root.name, "model", 1, **supplied)

    def test_plate_height_limits_and_speed_aliases_fail_closed(self):
        quality = {"values": {"layer_height": ".2", "layer_height_0": ".2"}}
        heights, speeds = _nozzle_plate_motion({}, {}, quality, .4, {"layer_height": .32}, {})
        self.assertEqual((heights, speeds), ({"layer_height": .32}, {}))
        for requested in ({"layer_height": .321}, {"initial_layer_print_height": .4}, {"outer_wall_speed": 37}):
            with self.subTest(requested=requested), self.assertRaises(CuraPlateProcessProfileError):
                _nozzle_plate_motion({}, {}, quality, .4, requested, {})
        with patch("slicer_worker.cura_profile_binding._effective_properties", return_value={
                "speed_wall_0": "speed_wall", "machine_max_feedrate_x": 500, "machine_max_feedrate_y": 500,
                "speed_wall_0_flooring": "speed_wall_0"}):
            self.assertEqual(_nozzle_plate_motion({}, {}, quality, .4, {"outer_wall_speed": 37},
                             {"flooring_pattern": "concentric"})[1], {"speed_wall_0": 37, "speed_wall_0_flooring": 37})

    def test_bounded_native_shell_counts_accept_zero_not_booleans_or_negative_counts(self):
        for key in ("top_layers", "bottom_layers", "initial_bottom_layers"):
            self.assertEqual(_checked_literal(key, 0), key + "=0")
            self.assertEqual(_checked_literal(key, 7), key + "=7")
            for invalid in (True, -1, 21, 7.0, "7"):
                with self.subTest(key=key, invalid=invalid), self.assertRaises(WorkerError):
                    _checked_literal(key, invalid)

    def test_exterior_intent_is_opt_in_and_cli_rejects_unbounded_literals(self):
        self.assertEqual(_nozzle_exterior_settings({}, {}, {"values": {}}, .4, None, None), {})
        for top, bottom in (("concentric", None), (None, "zigzag"), (None, "monotonic_lines")):
            with self.subTest(top=top, bottom=bottom), self.assertRaises(CuraExteriorSurfaceProfileError):
                _nozzle_exterior_settings({}, {}, {"values": {}}, .4, top, bottom)
        for key, value in (("roofing_pattern", "triangle"), ("flooring_layer_count", True),
                           ("flooring_monotonic", True), ("top_bottom_pattern_0", "monotonic_lines"),
                           ("roofing_line_width", 3), ("flooring_material_flow", 110), ("speed_flooring", 0)):
            with self.subTest(key=key, value=value), self.assertRaises(WorkerError):
                _checked_literal(key, value)
        self.assertEqual(_checked_literal("roofing_monotonic", True), "roofing_monotonic=true")
        self.assertEqual(_checked_literal("top_bottom_pattern_0", "concentric"), "top_bottom_pattern_0=concentric")

    def test_signed_quality_and_exact_material_apply_in_separate_scopes(self):
        result = self.bind()
        self.assertEqual(result.settings, {
            "layer_height": 0.12, "wall_line_count": 3, "support_enable": False,
            "material_bed_temperature": 62, "material_bed_temperature_layer_0": 62,
        })
        self.assertEqual(result.tools, {0: {
            "material_print_temperature": 201, "material_print_temperature_layer_0": 201,
            "material_initial_print_temperature": 191, "material_final_print_temperature": 186,
            "cool_min_temperature": 201,
        }})
        self.assertEqual(result.sources["quality"]["not_mapped"], ["top_bottom_thickness"])
        self.assertTrue(result.sources["materials"][0]["exact_machine_match"])
        self.assertEqual(result.sources["quality"]["sha256"],
                         hashlib.sha256((self.root/"resources"/QUALITY).read_bytes()).hexdigest())

    def test_only_known_shell_aliases_bind_per_tool_widths(self):
        widths = {
            "machine_nozzle_size": {"default_value": .4},
            "line_width": {"value": "machine_nozzle_size", "default_value": .4},
            "wall_line_width": {"value": "line_width", "default_value": .4},
            "wall_line_width_0": {"value": "wall_line_width", "default_value": .4},
            "wall_line_width_x": {"value": "wall_line_width", "default_value": .4},
        }
        self.write("definitions/fdmprinter.def.json", {
            "version": 2, "name": "Base", "settings": {**NATIVE, **widths},
        })
        for nozzle, outer_value, wanted in (
            (.4, "wall_line_width", {}),
            (.5, "wall_line_width", {"wall_line_width_0": .5, "wall_line_width_x": .5}),
            (.5, .42, {"wall_line_width_x": .5}),
            (.5, "wall_line_width * 1.1", {"wall_line_width_x": .5}),
            (3, "wall_line_width", {}),
        ):
            with self.subTest(nozzle=nozzle, outer=outer_value):
                self.write("extruders/train.def.json", {
                    "version": 2, "name": "Tool",
                    "overrides": {"machine_nozzle_size": {"default_value": nozzle},
                                  "wall_line_width_0": {"value": outer_value}},
                })
                self.seal()
                tools = self.bind().tools[0]
                self.assertEqual({key: val for key, val in tools.items() if key.startswith("wall_line_width")},
                                 wanted)
                self.assertEqual(tools["material_print_temperature"], 201)
        self.write("extruders/train.def.json", {
            "version": 2, "name": "Tool", "overrides": {"machine_nozzle_size": {"default_value": .5}},
        })
        quality = self.root / "resources" / QUALITY
        quality.write_text(quality.read_text() + "wall_line_width = 0.52\n")
        self.seal()
        self.assertNotIn("wall_line_width_x", self.bind().tools[0])
        self.assertEqual(_checked_literal("wall_line_width_0", .5), "wall_line_width_0=0.5")
        for value in (True, "0.5", "machine_nozzle_size", .01, 2.1, float("inf")):
            with self.subTest(value=value), self.assertRaises(WorkerError):
                _checked_literal("wall_line_width_0", value)

    def test_sparse_infill_keeps_signed_angles_and_per_model_density_law(self):
        graph = {**_NOZZLE_SURFACE_ALIASES, "infill_sparse_density": 20, "infill_angles": _NOZZLE_INFILL_ANGLES}
        def effective(_, __, keys):
            return {k: graph[k] for k in keys}

        profile = {"values": {"layer_height": "0.2"}}
        with patch("slicer_worker.cura_profile_binding._effective_properties", side_effect=effective):
            for mode, spacing, angles in (("cubic", 6, "[]"), ("lines", 2, "[]"), ("grid", 4, "[]"),
                                          ("gyroid", 2, "[0]"), ("honeycomb", 2.5333333, "[0,60,120]"),
                                          ("lightning", 3.2, "[]"), ("quarter_cubic", 4, "[]")):
                with self.subTest(mode=mode):
                    values = _nozzle_surface_settings({}, {}, profile, .4, mode)
                    self.assertEqual(values["infill_pattern"], mode)
                    self.assertAlmostEqual(values["infill_line_distance"], spacing)
                    self.assertEqual(_checked_literal("infill_angles", values["infill_angles"]), "infill_angles=" + angles)
                    self.assertEqual(nozzle_density_settings(.4, 0, mode)["infill_line_distance"], 0)
                    self.assertEqual(nozzle_density_settings(.4, 70, mode)["infill_pattern"], mode)
            default = _nozzle_surface_settings({}, {}, profile, .4)
            self.assertEqual(default["infill_pattern"], "cubic")
            self.assertNotIn("infill_angles", default)
            self.assertEqual(nozzle_density_settings(.4, 70)["infill_pattern"], "lines")
            with self.assertRaises(CuraInfillPatternProfileError):
                _nozzle_surface_settings({}, {}, {"values": {**profile["values"], "infill_angles": "[90]"}}, .4, "grid")
            graph["infill_angles"] = "[180]"
            with self.assertRaises(CuraInfillPatternProfileError):
                _nozzle_surface_settings({}, {}, profile, .4, "grid")
        for invalid in ("[90]", "[0,60,120] -s", "[0, 60, 120]", [0], None):
            with self.subTest(invalid=invalid), self.assertRaises(WorkerError):
                _checked_literal("infill_angles", invalid)
        with self.assertRaises(CuraInfillPatternProfileError):
            nozzle_density_settings(.4, 20, "adaptivecubic")

    def test_plain_seam_modes_use_signed_model_relative_rear_and_never_approximate_aligned(self):
        graph = {**_NOZZLE_SEAM_GRAPH, "machine_depth": 260}
        with patch("slicer_worker.cura_profile_binding._effective_properties", return_value=graph):
            rear = _nozzle_seam_settings({}, {}, {"values": {}}, "rear")
            self.assertEqual((rear["z_seam_type"], rear["z_seam_x"], rear["z_seam_y"]), ("back", 0, 130))
            self.assertIs(rear["z_seam_relative"], True)
            for choice, native in (("nearest", "shortest"), ("random", "random")):
                values = _nozzle_seam_settings({}, {}, {"values": {}}, choice)
                self.assertEqual(values["z_seam_type"], native)
                self.assertIs(values["z_seam_relative"], False)
                self.assertNotIn("z_seam_y", values)
            for key, value in rear.items():
                _checked_literal(key, value)
            for choice, values in (("aligned", {}), ("rear", {"z_seam_y": "150"}),
                                   ("rear", {"machine_depth": "130"}), ([], {})):
                with self.subTest(choice=choice, values=values), self.assertRaises(CuraSeamProfileError):
                    _nozzle_seam_settings({}, {}, {"values": values}, choice)
        with (patch("slicer_worker.cura_profile_binding._effective_properties",
                    return_value={**graph, "z_seam_y": "machine_depth * 2"}),
              self.assertRaises(CuraSeamProfileError)):
            _nozzle_seam_settings({}, {}, {"values": {}}, "rear")
        for key, value in (("z_seam_type", "sharpest_corner"), ("z_seam_x", 30),
                           ("z_seam_y", 0), ("z_seam_y", 1001), ("z_seam_relative", 1),
                           ("z_seam_on_vertex", True), ("layer_start_at_z_seam", True)):
            with self.subTest(key=key, value=value), self.assertRaises(WorkerError):
                _checked_literal(key, value)

    def test_ironing_flags_and_geometry_follow_signed_expressions(self):
        profile = {"values": {"speed_print": "60"}}
        with patch("slicer_worker.cura_profile_binding._effective_properties", return_value=_NOZZLE_IRON_GRAPH):
            mode = _nozzle_ironing_settings({}, {}, profile, .6, "topmost")
            self.assertTrue(mode["ironing_enabled"])
            self.assertTrue(mode["ironing_only_highest_layer"])
            self.assertAlmostEqual(mode["ironing_inset"], .57)
            self.assertEqual(mode["speed_ironing"], 20)
            for key, value in mode.items():
                _checked_literal(key, value)
            self.assertFalse(_nozzle_ironing_settings({}, {}, profile, .4, "top")["ironing_only_highest_layer"])
            self.assertFalse(_nozzle_ironing_settings({}, {}, profile, .4, "no ironing")["ironing_enabled"])
            for overrides, mode in ((profile, "solid"), ({"values": {"ironing_flow": "90"}}, "top")):
                with self.subTest(overrides=overrides, mode=mode), self.assertRaises(CuraIroningProfileError):
                    _nozzle_ironing_settings({}, {}, overrides, .4, mode)
        with (patch("slicer_worker.cura_profile_binding._effective_properties",
                    return_value={**_NOZZLE_IRON_GRAPH, "speed_ironing": "speed_travel"}),
              self.assertRaises(CuraIroningProfileError)):
            _nozzle_ironing_settings({}, {}, profile, .4, "top")
        for key, value in (("ironing_monotonic", True), ("ironing_enabled", 1), ("ironing_pattern", "lines"),
                           ("ironing_flow", 90), ("ironing_line_spacing", "-s")):
            with self.subTest(key=key, value=value), self.assertRaises(WorkerError):
                _checked_literal(key, value)

    def test_raft_formulas_bind_current_signed_width_height_and_overlap(self):
        profile = {"values": {"layer_height_0": "0.2", "layer_height": "0.16"}}
        with patch("slicer_worker.cura_profile_binding._effective_properties", return_value=_NOZZLE_RAFT_GRAPH):
            settings = _nozzle_raft_settings({}, {}, profile, .6)
            self.assertEqual(settings["raft_base_thickness"], .24)
            self.assertEqual(settings["raft_interface_thickness"], .24)
            self.assertEqual(settings["raft_surface_thickness"], .16)
            self.assertEqual(settings["raft_base_line_spacing"], 2.4)
            self.assertEqual(settings["raft_interface_line_spacing"], 1.4)
            self.assertEqual(settings["layer_0_z_overlap"], .15)
            for key, value in settings.items():
                _checked_literal(key, value)
            with self.assertRaisesRegex(WorkerError, "unqualified raft"):
                _nozzle_raft_settings({}, {}, {"values": {**profile["values"], "raft_margin": "8"}}, .6)
        with (patch("slicer_worker.cura_profile_binding._effective_properties",
                    return_value={**_NOZZLE_RAFT_GRAPH, "raft_surface_line_spacing": "line_width / 2"}),
              self.assertRaisesRegex(WorkerError, "unqualified raft")):
            _nozzle_raft_settings({}, {}, profile, .6)

    def test_tree_support_formulas_preserve_the_signed_angle_width_and_roof_choice(self):
        source = {"support_angle": 63, "support_line_width": .6, "support_roof_enable": True,
                  "support_type": "everywhere"}
        with patch("slicer_worker.cura_profile_binding._effective_properties", return_value=_NOZZLE_TREE_GRAPH):
            settings = _qualified_nozzle_tree({}, {}, {"values": {}}, source)
            self.assertEqual(settings["support_structure"], "tree")
            self.assertEqual(settings["support_tree_angle_slow"], 42)
            self.assertEqual(settings["support_tree_tip_diameter"], 1.2)
            self.assertEqual(settings["support_tree_top_rate"], 30)
            self.assertEqual(settings["support_infill_rate"], 0)
            self.assertEqual(settings["support_tree_rest_preference"], "graceful")
            floor = _qualified_nozzle_tree({}, {}, {"values": {}}, dict(source, support_type="buildplate"))
            self.assertEqual(floor["support_tree_rest_preference"], "buildplate")
            with self.assertRaises(CuraTreeProfileError):
                _qualified_nozzle_tree({}, {}, {"values": {"support_tree_branch_diameter": "7"}}, source)
        with (patch("slicer_worker.cura_profile_binding._effective_properties",
                    return_value={**_NOZZLE_TREE_GRAPH, "support_tree_branch_diameter": 7}),
              self.assertRaises(CuraTreeProfileError)):
            _qualified_nozzle_tree({}, {}, {"values": {}}, source)

    def test_nozzle_variant_requires_verified_literal_and_matching_tool_quality(self):
        variant = "variants/model_0.6.inst.cfg"
        tool_quality = "quality/test/model_0.6_PLA_super.inst.cfg"
        q = self.root / "resources" / QUALITY
        q.write_text(q.read_text().replace("type = quality", "type = quality\nquality_type = super")
                     + "\nsupport_interface_height = =layer_height*4\n")
        alias = {"line_width": "machine_nozzle_size", "wall_line_width": "line_width",
                 "wall_line_width_0": "wall_line_width", "wall_line_width_x": "wall_line_width"}
        self.write("definitions/fdmprinter.def.json", {
            "version": 2, "name": "Base",
            "settings": {**NATIVE, "infill_sparse_density": {"default_value": 20},
                         **{k: {"value": v} for k, v in (alias | _NOZZLE_SURFACE_ALIASES
                              | _NOZZLE_ADHESION_GRAPH | _NOZZLE_SUPPORT_GRAPH).items()}},
        })
        variant_contents = """[general]
definition = model
name = 0.6mm Nozzle
[metadata]
hardware_type = nozzle
type = variant
[values]
machine_nozzle_size = 0.6
"""
        variant_file = self.write(variant, variant_contents)
        tool_contents = """[general]
definition = model
name = Super
[metadata]
type = quality
quality_type = super
variant = 0.6mm Nozzle
material = generic_pla
[values]
"""
        tool_file = self.write(tool_quality, tool_contents)
        self.seal()
        selectors = {"variant_path": variant, "variant_quality_path": tool_quality}
        with self.assertRaisesRegex(WorkerError, "not qualified"):
            self.bind(**selectors)
        with patch.dict("slicer_worker.cura_profile_binding._NOZZLE_WITNESS",
                        {("5.14.0", "model", variant): (variant, QUALITY, tool_quality, MATERIAL)}):
            result = self.bind(**selectors)
            self.assertEqual({k: result.tools[0][k] for k in
                              ("machine_nozzle_size", "wall_line_width_0", "wall_line_width_x")},
                             {"machine_nozzle_size": .6, "wall_line_width_0": .6, "wall_line_width_x": .6})
            self.assertEqual(result.tools[0]["infill_line_distance"], 9)
            self.assertEqual(result.tools[0]["infill_pattern"], "cubic")
            self.assertEqual(result.tools[0]["skin_line_width"], .6)
            self.assertEqual(result.tools[0]["infill_line_width"], .6)
            self.assertEqual(result.tools[0]["infill_sparse_thickness"], .12)
            self.assertEqual(result.settings["adhesion_type"], "skirt")
            self.assertEqual(result.tools[0]["skirt_line_count"], 3)
            self.assertEqual(result.tools[0]["brim_line_count"], 14)
            self.assertEqual(result.tools[0]["support_line_distance"], 3)
            self.assertEqual(result.tools[0]["support_pattern"], "zigzag")
            self.assertEqual(result.tools[0]["support_roof_pattern"], "grid")
            self.assertAlmostEqual(result.tools[0]["support_roof_height"], .48)
            self.assertAlmostEqual(result.tools[0]["support_bottom_distance"], .24)
            floor = self.bind(**selectors, _buildplate_supports=True)
            self.assertEqual(floor.settings["support_type"], "buildplate")
            self.assertEqual(floor.tools[0]["support_type"], "buildplate")
            self.assertEqual(floor.tools[0]["support_bottom_distance"], 0)
            self.assertEqual(floor.tools[0]["support_top_distance"], result.tools[0]["support_top_distance"])
            self.assertEqual(_checked_literal("support_type", "buildplate"), "support_type=buildplate")
            with self.assertRaises(WorkerError):
                _checked_literal("support_type", "arbitrary")
            self.assertNotIn("support_interface_height", result.sources["quality"]["not_mapped"])
            original_quality = q.read_text()
            for override, rejection in (
                ("brim_width = 7.0", "unqualified skirt or brim"),
                ("support_pattern = grid", "unqualified normal support"),
            ):
                q.write_text(original_quality + override + "\n")
                self.seal()
                with self.assertRaisesRegex(WorkerError, rejection):
                    self.bind(**selectors)
            q.write_text(original_quality)
            self.seal()
            self.assertEqual(result.sources["nozzle"]["sha256"],
                             hashlib.sha256(variant_file.read_bytes()).hexdigest())
            variant_file.write_text(variant_contents.replace("0.6\n", "0.8\n"))
            with self.assertRaisesRegex(WorkerError, "digest"):
                self.bind(**selectors)
            variant_file.write_text(variant_contents)
            for text in (tool_contents.replace("super", "normal"),
                         tool_contents.replace("generic_pla", "generic_abs"),
                         tool_contents + "wall_line_width = 0.5\n"):
                tool_file.write_text(text)
                self.seal()
                with self.assertRaisesRegex(WorkerError, "unsupported setting precedence"):
                    self.bind(**selectors)
            tool_file.write_text(tool_contents)
            base = self.root / "resources/definitions/fdmprinter.def.json"
            original = json.loads(base.read_text())
            original["settings"]["skin_line_width"]["value"] = "line_width * 1.1"
            self.write("definitions/fdmprinter.def.json", original)
            self.seal()
            with self.assertRaisesRegex(WorkerError, "unqualified skin or infill expressions"):
                self.bind(**selectors)
        with self.assertRaises(WorkerError):
            _checked_literal("infill_pattern", "cross_3d")
        with self.assertRaises(WorkerError):
            _checked_literal("infill_line_distance", -1)
        self.assertEqual(_checked_literal("support_structure", "tree"), "support_structure=tree")
        for key, value in (("support_structure", "organic"), ("support_roof_enable", 1),
                           ("support_initial_layer_line_distance", -1), ("brim_line_count", 1.5),
                           ("initial_layer_line_width_factor", True), ("support_roof_line_width", "0.6")):
            with self.subTest(key=key), self.assertRaises(WorkerError):
                _checked_literal(key, value)
        for width in ("0.6", True, 0, 3, float("nan")):
            with self.subTest(width=width), self.assertRaises(WorkerError):
                _checked_literal("machine_nozzle_size", width)

    def test_rejects_tampering_and_wrong_asset_path(self):
        with self.assertRaises(WorkerError):
            self.bind(quality_path="quality/../" + QUALITY)
        p = self.root / "resources" / MATERIAL
        p.write_bytes(p.read_bytes().replace(b"201", b"205"))
        with self.assertRaises(WorkerError):
            self.bind()

    def test_rejects_unrelated_qualities_and_unsupported_expressions(self):
        p = self.root / "resources" / QUALITY
        original = p.read_text()
        for old, new in (("definition = model", "definition = other"),
                         ("global_quality = true", "global_quality = false"),
                         ("0.12", "=0.3 * 0.4"),
                         ("0.12", "0.99")):
            with self.subTest(new=new):
                p.write_text(original.replace(old, new))
                self.seal()
                with self.assertRaises(WorkerError):
                    self.bind()

    def test_s8_layer_height_formula_only_uses_neutral_prepared_placement(self):
        source = self.root / "resources" / QUALITY
        original = source.read_text().replace("definition = model", "definition = ultimaker_s8")
        self.write("definitions/ultimaker_s8.def.json", {
            "version": 2, "name": "Machine", "inherits": "model",
        })

        def bind(**kwargs):
            return bind_signed_cura_profiles(
                self.root, self.root.name, "ultimaker_s8", 1, quality_path=QUALITY, **kwargs,
            )

        for base in ("0.06", "0.1", "0.15", "0.2", "0.3", "0.4"):
            formula = f"=round({base} * material_shrinkage_percentage_z / 100, 5)"
            source.write_text(original.replace("0.12", formula))
            self.seal()
            with self.subTest(base=base):
                self.assertEqual(bind(preserve_placement=True).settings["layer_height"], float(base))
                with self.assertRaises(WorkerError):
                    bind()
        for formula in ("=round(0.01 * material_shrinkage_percentage_z / 100, 5)",
                        "=round(0.2 * material_shrinkage_percentage_xy / 100, 5)",
                        "=round(0.2 * material_shrinkage_percentage_z / 100, 5)+1"):
            source.write_text(original.replace("0.12", formula))
            self.seal()
            with self.subTest(formula=formula), self.assertRaises(WorkerError):
                bind(preserve_placement=True)

    def test_s8_signed_temperature_subtraction_stays_bounded(self):
        s8 = {"cool_min_temperature": {"value": "material_print_temperature-15"},
              "material_initial_print_temperature": {"value": "material_print_temperature - 5"}}
        defs = {"s8": json.dumps({"version": 2, "name": "S8", "overrides": s8}),
                "base": json.dumps({"version": 2, "name": "Base", "settings": NATIVE})}
        targets = _hotend_targets(defs, {}, 205)
        self.assertEqual(targets["cool_min_temperature"], 190)
        self.assertEqual(targets["material_initial_print_temperature"], 200)
        with self.assertRaises(WorkerError):
            _hotend_targets(defs, {}, 100)

    def test_standby_requires_effective_and_cli_independent_heaters(self):
        from slicer_worker.cura_profile_binding import _independent_nozzle_heaters

        props = {"machine_extruders_share_heater": {"default_value": False},
                 "machine_nozzle_temp_enabled": {"default_value": True}}
        config = {"version": 2, "name": "Machine", "settings": props}
        machine = {"base": json.dumps(config)}
        self.assertTrue(_independent_nozzle_heaters(machine, {}))
        for setting in ({"value": True}, {"default_value": True, "value": False}, {"value": "depends_on_tool"}):
            overrides = {"machine_extruders_share_heater": setting}
            train = {"tool": json.dumps({"version": 2, "name": "Tool", "overrides": overrides})}
            self.assertFalse(_independent_nozzle_heaters(machine, train))
        self.assertFalse(_independent_nozzle_heaters({}, {}))
        for val in (True, "165", float("nan"), float("inf"), 10**400, -1, 351):
            with self.subTest(val=val), self.assertRaises(WorkerError):
                _checked_literal("material_standby_temperature", val)
        self.assertEqual(_checked_literal("material_standby_temperature", 0), "material_standby_temperature=0")

    def test_material_never_bypasses_tool_or_diameter_constraints(self):
        with self.assertRaises(WorkerError):
            self.bind(material_paths={1: MATERIAL})
        p = self.root / "resources" / MATERIAL
        p.write_bytes(p.read_bytes().replace(b"1.75", b"2.85"))
        self.seal()
        with self.assertRaises(CuraFilamentDiameterError):
            self.bind()

    def test_qualified_runner_uses_bound_settings_and_revalidates_source(self):
        receipt = {"candidate_only": True, "status": "baseline_qualified",
                   "source_receipt_sha256": "a" * 64}
        with (patch.object(cura_qualified_runner, "read_qualified_cura_version",
                           return_value=(self.root, receipt)) as admitted,
              patch.object(cura_qualified_runner, "run_staged_acceptance",
                           return_value={"status": "completed", "version": self.root.name,
                                         "candidate_only": True}) as native):
            output = cura_qualified_runner.run_qualified_cura_offline(
                self.store, self.root.name, self.store.parent / "scratch",
                machine_id="model", quality_path=QUALITY, material_paths={0: MATERIAL},
            )
        self.assertEqual(admitted.call_count, 2)
        self.assertEqual(native.call_args.kwargs["layer_height"], 0.12)
        self.assertEqual(output["profile_sources"]["quality"]["resource"], QUALITY)

    def test_manual_nominal_must_not_leave_stale_material_targets(self):
        with self.assertRaises(ValueError):
            cura_acceptance.run_staged_acceptance(
                self.root, self.root.parent/"scratch", tool_temperatures={0: 220},
                _profile_binding=self.bind(),
            )
