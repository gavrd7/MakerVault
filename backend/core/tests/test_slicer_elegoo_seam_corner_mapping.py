"""Regression qualification for MakerVault's actual production Elegoo left seam.

The official v1.5.3.5 real-binary experiment independently gates this path.
These tests ensure the very narrow native 3MF mapping cannot mutate the user's
draft, touch a non-left surface, or silently turn into a process override.
"""
import copy
import io
import json
import zipfile

from defusedxml import ElementTree as ET
from django.test import SimpleTestCase

from core.slicer_elegoo_seam_corner import (
    augment_elegoo_left_seam_for_native, _clip_scalar)
from core.slicer_plate_3mf import build_plate_3mf
from core.slicer_semantic_painting import validate_semantic_paint
from scripts.build_snapmaker_semantic_fixture import make
from slicer_worker.three_mf_validation import validate_worker_3mf


NS = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"


class NativeElegooLeftCornerProductionTests(SimpleTestCase):
    def setUp(self):
        _project, self.source = make(
            "seam", preserve_native_placement=True,
            full_facet=True, seam_face="left", return_source=True)

    def test_original_draft_and_mesh_remain_identical_and_native_plate_is_valid(self):
        before = json.dumps(self.source[0], sort_keys=True)
        adapted = augment_elegoo_left_seam_for_native(self.source)
        self.assertEqual(before, json.dumps(self.source[0], sort_keys=True))
        self.assertIs(adapted[1], self.source[1])
        self.assertIsNot(adapted[0], self.source[0])
        user = validate_semantic_paint(self.source[0]["seam_paint"], "seam")
        native = validate_semantic_paint(adapted[0]["seam_paint"], "seam")
        self.assertEqual(user["signature"], native["signature"])
        self.assertGreater(len(native["regions"][0]["patches"]),
                           len(user["regions"][0]["patches"]))
        self.assertEqual(
            native["regions"][0]["patches"][:len(user["regions"][0]["patches"])],
            user["regions"][0]["patches"])
        native_plate = build_plate_3mf(
            [adapted], bed_width=220, bed_depth=220,
            preserve_native_object_placement=True)
        self.assertTrue(validate_worker_3mf(native_plate))
        with zipfile.ZipFile(io.BytesIO(native_plate)) as archive:
            root = ET.fromstring(archive.read("3D/3dmodel.model"))
        triangles = root.findall(f".//{NS}triangle")
        native_flags = [row for row in triangles if row.get("paint_seam") == "4"]
        self.assertGreater(len(native_flags), 2)
        self.assertLess(len(native_flags), len(triangles))

    def test_added_masks_only_touch_real_adjacent_corners(self):
        source = self.source
        adapted = augment_elegoo_left_seam_for_native(source)
        old = source[0]["seam_paint"]["regions"][0]["patches"]
        patches = adapted[0]["seam_paint"]["regions"][0]["patches"][len(old):]
        self.assertGreater(len(patches), 0)
        self.assertTrue(all(
            max(point[0] for point in p["polygon"]) <= -9.5 + 1e-5
            for p in patches))
        self.assertTrue(all(
            max(abs(point[1]) for point in p["polygon"]) >= 10 - 1e-5
            for p in patches))
        self.assertTrue(all(
            all(point[2] >= -.0001 and point[2] <= 20.0001
                for point in p["polygon"])
            for p in patches))

    def test_non_left_source_and_modified_mesh_are_rejected(self):
        for face in ("front", "back", "right"):
            with self.subTest(face=face):
                _project, other = make(
                    "seam", preserve_native_placement=True,
                    full_facet=True, seam_face=face, return_source=True)
                with self.assertRaises(ValueError):
                    augment_elegoo_left_seam_for_native(other)
        changed = copy.deepcopy(self.source[0])
        changed["seam_paint"]["signature"] = "0:broken"
        with self.assertRaises(ValueError):
            augment_elegoo_left_seam_for_native((changed, self.source[1]))

    def test_research_width_and_unverified_rotations_are_rejected(self):
        with self.assertRaises(ValueError):
            augment_elegoo_left_seam_for_native(self.source, width_mm=2.0)
        for change in (
            {"rotation_deg": 90},
            {"rotation_xyz_deg": [1, 0]},
            {"scale_percent": 120},
            {"z_mm": 1},
        ):
            with self.subTest(change=change):
                altered = {**self.source[0], **change}
                with self.assertRaises(ValueError):
                    augment_elegoo_left_seam_for_native(
                        (altered, self.source[1]))

    def test_no_corner_touch_does_not_invent_painted_corner(self):
        changed = copy.deepcopy(self.source[0])
        for patch in changed["seam_paint"]["regions"][0]["patches"]:
            polygon = _clip_scalar(
                patch["polygon"], 1, -8, above=True)
            polygon = _clip_scalar(polygon, 1, 8, above=False)
            if len(polygon) < 3:
                self.skipTest("Native source triangle has no central left segment.")
            patch["polygon"] = polygon
        with self.assertRaisesRegex(ValueError, "adjacent"):
            augment_elegoo_left_seam_for_native((changed, self.source[1]))
