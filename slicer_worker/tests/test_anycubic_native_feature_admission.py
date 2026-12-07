"""Future Anycubic releases admit only independently reviewed source effects."""
import io
import unittest
import zipfile
from xml.etree import ElementTree as ET

from slicer_worker.anycubic_native_feature_admission import required_anycubic_native_features
from slicer_worker.runner import WorkerError
from slicer_worker.tests.test_anycubic_native_project import fixture, NS


def project(*, facets=(), layer=False, modifiers=(), single=False):
    with zipfile.ZipFile(io.BytesIO(fixture(painted=single))) as archive:
        members = {name: archive.read(name) for name in archive.namelist()}
    model = ET.fromstring(members["3D/3dmodel.model"])
    face = next(model.iter(NS + "triangle"))
    for attribute in facets:
        face.set(attribute, "8" if attribute == "paint_color" else "4")
    members["3D/3dmodel.model"] = ET.tostring(model)
    settings = ET.fromstring(members["Metadata/model_settings.config"])
    parent = settings.find("object")
    for subtype in modifiers:
        ET.SubElement(parent, "part", {"id": "100", "subtype": subtype})
    members["Metadata/model_settings.config"] = ET.tostring(settings)
    if layer:
        members["Metadata/layer_config_ranges.xml"] = b"<objects/>"
    with io.BytesIO() as output:
        with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, data in members.items():
                archive.writestr(name, data)
        return output.getvalue()


class AnycubicFutureNativeAdmissionTests(unittest.TestCase):
    def test_plain_multitool_requires_only_existing_proven_baseline(self):
        self.assertEqual(required_anycubic_native_features(project()),
                         frozenset({"single_material_gcode", "multi_material_gcode"}))

    def test_each_source_effect_needs_its_own_native_receipt(self):
        for attr, feature in (
            ("paint_color", "colour_painting"),
            ("paint_seam", "seam_painting"),
            ("paint_supports", "support_painting"),
            ("paint_fuzzy_skin", "fuzzy_painting"),
        ):
            with self.subTest(attr=attr):
                result = required_anycubic_native_features(project(facets=(attr,)))
                self.assertIn(feature, result)
                self.assertNotIn("combined_features", result)
        self.assertIn("variable_layers", required_anycubic_native_features(
            project(layer=True)))
        self.assertIn("positive_modifiers", required_anycubic_native_features(
            project(modifiers=("modifier_part",))))
        self.assertIn("negative_volumes", required_anycubic_native_features(
            project(modifiers=("negative_part",))))

    def test_combined_source_requires_independent_combination_and_each_effect(self):
        required = required_anycubic_native_features(project(
            facets=("paint_color", "paint_seam", "paint_fuzzy_skin"),
            layer=True, modifiers=("modifier_part", "negative_part")))
        self.assertEqual(required, frozenset({
            "single_material_gcode", "multi_material_gcode", "colour_painting",
            "seam_painting", "fuzzy_painting", "variable_layers",
            "positive_modifiers", "negative_volumes", "combined_features",
        }))

    def test_only_exactly_proven_single_model_semantic_combinations_are_admitted(self):
        for channels, layer in (
            (("paint_color", "paint_seam"), False),
            (("paint_color", "paint_supports"), False),
            (("paint_color", "paint_fuzzy_skin"), False),
            (("paint_color", "paint_seam", "paint_supports", "paint_fuzzy_skin"), False),
            (("paint_color",), True),
            (("paint_color", "paint_seam"), True),
            (("paint_color", "paint_supports"), True),
            (("paint_color", "paint_fuzzy_skin"), True),
            (("paint_color", "paint_seam", "paint_supports", "paint_fuzzy_skin"), True),
        ):
            with self.subTest(channels=channels, layers=layer):
                required = required_anycubic_native_features(
                    project(facets=channels, layer=layer, single=True))
                self.assertIn("semantic_paint_combinations", required)
                self.assertNotIn("combined_features", required)
        for params in (
            {"facets": ("paint_seam", "paint_supports")},
            {"facets": ("paint_color", "paint_seam"), "modifiers": ("negative_part",)},
            {"facets": ("paint_color", "paint_supports"), "modifiers": ("modifier_part",)},
        ):
            with self.subTest(params=params):
                required = required_anycubic_native_features(project(**params))
                self.assertIn("combined_features", required)
                self.assertNotIn("semantic_paint_combinations", required)

    def test_painted_positive_and_negative_volumes_have_narrow_independent_proofs(self):
        for subtype, feature, native_feature in (
            ("negative_part", "painted_negative_region", "negative_volumes"),
            ("modifier_part", "painted_positive_region", "positive_modifiers"),
        ):
            with self.subTest(subtype=subtype):
                required = required_anycubic_native_features(project(
                    facets=("paint_color",), modifiers=(subtype,), single=True))
                self.assertIn(feature, required)
                self.assertIn(native_feature, required)
                self.assertNotIn("combined_features", required)
                self.assertNotIn("semantic_paint_combinations", required)
        # The same cutter with untested extra seam effects, multiple parts,
        # or without colour must not inherit a painting-combination receipt.
        for params in (
            {"facets": ("paint_color", "paint_seam"), "modifiers": ("negative_part",)},
            {"facets": ("paint_color",), "modifiers": ("negative_part", "modifier_part")},
        ):
            required = required_anycubic_native_features(project(**params))
            self.assertIn("combined_features", required)
            self.assertNotIn("painted_negative_region", required)

    def test_real_two_model_seam_and_fuzzy_facets_need_their_own_receipt(self):
        from pathlib import Path
        import runpy
        import sys
        from unittest.mock import patch
        probe = Path(__file__).resolve().parents[2] / "scripts"
        with patch.object(sys, "path", [str(probe), *sys.path]):
            source = runpy.run_path(str(probe / "probe_anycubic_kobra_x_3mf.py"))
        project_bytes = source["multi_painted_cube_project"]()
        required = required_anycubic_native_features(project_bytes)
        self.assertEqual(required, frozenset({
            "single_material_gcode", "multi_material_gcode",
            "colour_painting", "seam_painting", "fuzzy_painting",
            "two_model_painted_semantics"}))
        matching = required_anycubic_native_features(
            source["multi_painted_cube_project"](layers=True, independent=False))
        self.assertIn("two_model_painted_shared_layers", matching)
        self.assertNotIn("two_model_painted_semantics", matching)
        self.assertNotIn("combined_features", matching)
        independent = required_anycubic_native_features(
            source["multi_painted_cube_project"](layers=True, independent=True))
        self.assertIn("two_model_painted_independent_layers", independent)
        self.assertNotIn("combined_features", independent)
        self.assertNotIn("two_model_painted_semantics", independent)
        self.assertNotIn("two_model_painted_shared_layers", independent)
        from slicer_worker.anycubic_native_feature_admission import (
            validate_anycubic_independent_tower)
        self.assertIsNone(validate_anycubic_independent_tower(
            independent, {"enable_prime_tower": "0"}))
        self.assertIsNone(validate_anycubic_independent_tower(
            independent, {"enable_prime_tower": ["0"]}))
        for setting in ("1", ["1"], None, True):
            with self.subTest(tower=setting), self.assertRaisesRegex(
                    WorkerError, "prime tower explicitly disabled"):
                validate_anycubic_independent_tower(
                    independent, {"enable_prime_tower": setting})
        # Matching bands may use the normal reviewed native tower.
        self.assertIsNone(validate_anycubic_independent_tower(
            matching, {"enable_prime_tower": "1"}))
        with zipfile.ZipFile(io.BytesIO(project_bytes)) as archive:
            members = {name: archive.read(name) for name in archive.namelist()}
        model = ET.fromstring(members["3D/3dmodel.model"])
        objects = list(model.iter(NS + "object"))
        first_colour = next(t.get("paint_color") for t in
                            objects[0].iter(NS + "triangle")
                            if t.get("paint_color") is not None)
        for face in objects[1].iter(NS + "triangle"):
            if face.get("paint_color") is not None:
                face.set("paint_color", first_colour)
        members["3D/3dmodel.model"] = ET.tostring(model)
        with io.BytesIO() as buffer:
            with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
                for name, contents in members.items():
                    archive.writestr(name, contents)
            required = required_anycubic_native_features(buffer.getvalue())
        self.assertIn("combined_features", required)
        self.assertNotIn("two_model_painted_semantics", required)

    def test_corrupt_metadata_cannot_weaken_feature_requirements(self):
        for bad in (b"not 3mf", b"", b"x" * 100):
            with self.subTest(length=len(bad)), self.assertRaises(WorkerError):
                required_anycubic_native_features(bad)


    def test_expanded_tools_accept_only_plain_source(self):
        from slicer_worker.anycubic_native_feature_admission import validate_expanded_plain_project
        validate_expanded_plain_project(project())
        for kwargs in ({"facets": ("paint_color",)}, {"facets": ("paint_supports",)},
                       {"layer": True}, {"modifiers": ("negative_part",)},
                       {"modifiers": ("modifier_part",)}):
            with self.subTest(kwargs=kwargs), self.assertRaises(WorkerError):
                validate_expanded_plain_project(project(**kwargs))
