"""Isolated research-only painted modifier input must retain exact T0/T1 ownership."""
import io
import unittest
import zipfile
from xml.etree import ElementTree as ET

from slicer_worker.modifier_3mf_validation import validate_modifier_fixture_3mf
from slicer_worker.runner import WorkerError
from slicer_worker.tests.test_modifier_3mf_validation import fixture

NS = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"


def painted_modifier(*, base_extruder="1", paint_modifier=False,
                     negative=False, wall_only=False):
    with zipfile.ZipFile(io.BytesIO(fixture())) as archive:
        members = {name: archive.read(name) for name in archive.namelist()}
    root = ET.fromstring(members["3D/3dmodel.model"])
    target = "3" if paint_modifier else "2"
    base = root.find(f"./{NS}resources/{NS}object[@id='{target}']")
    base.find(f"./{NS}mesh/{NS}triangles/{NS}triangle").set("paint_color", "8")
    members["3D/3dmodel.model"] = ET.tostring(root)
    config = ET.fromstring(members["Metadata/model_settings.config"])
    region = config.find("object").findall("part")[1]
    if negative:
        region.set("subtype", "negative_part")
        for meta in list(region):
            if meta.get("key") == "sparse_infill_density":
                region.remove(meta)
    if wall_only:
        for meta in region.findall("metadata"):
            if meta.get("key") == "sparse_infill_density":
                meta.set("key", "wall_loops")
                meta.set("value", "3")
    if base_extruder is not None:
        ET.SubElement(config.find("object"), "metadata", {
            "key": "extruder", "value": base_extruder})
    members["Metadata/model_settings.config"] = ET.tostring(config)
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as package:
        for name, data in members.items():
            package.writestr(name, data)
    return stream.getvalue()


class AnycubicPaintedModifierResearchContractTests(unittest.TestCase):
    def test_exact_base_extruder_is_admitted_in_research_only(self):
        source = painted_modifier()
        self.assertTrue(validate_modifier_fixture_3mf(
            source, allow_base_colour=True))
        with self.assertRaises(WorkerError):
            validate_modifier_fixture_3mf(source)
        # Absence is valid for original standalone research fixture.
        self.assertTrue(validate_modifier_fixture_3mf(
            painted_modifier(base_extruder=None), allow_base_colour=True))

    def test_other_tools_and_injected_owner_settings_remain_denied(self):
        for extruder in ("0", "2", "19", "-1", "T0", ""):
            with self.subTest(extruder=extruder), self.assertRaises(WorkerError):
                validate_modifier_fixture_3mf(
                    painted_modifier(base_extruder=extruder), allow_base_colour=True)
        with self.assertRaises(WorkerError):
            validate_modifier_fixture_3mf(
                painted_modifier(paint_modifier=True), allow_base_colour=True)

    def test_painted_negative_cutout_and_unproved_wall_region_are_rejected(self):
        for options in ({"negative": True}, {"wall_only": True}):
            with self.subTest(options=options), self.assertRaises(WorkerError):
                validate_modifier_fixture_3mf(
                    painted_modifier(**options), allow_base_colour=True)

    def test_exact_negative_geometry_can_reach_native_cli_only_in_explicit_probe(self):
        source = painted_modifier(negative=True)
        self.assertTrue(validate_modifier_fixture_3mf(
            source, allow_base_colour=True, allow_painted_negative_probe=True))
        for options in (
            {"allow_painted_negative_probe": True},
            {"allow_base_colour": True},
        ):
            with self.subTest(options=options), self.assertRaises(WorkerError):
                validate_modifier_fixture_3mf(source, **options)
        for changed in (
            painted_modifier(negative=True, paint_modifier=True),
            painted_modifier(negative=True, base_extruder="2"),
            painted_modifier(wall_only=True),
        ):
            with self.subTest(size=len(changed)), self.assertRaises(WorkerError):
                validate_modifier_fixture_3mf(
                    changed, allow_base_colour=True,
                    allow_painted_negative_probe=True)

