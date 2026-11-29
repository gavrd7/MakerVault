"""Research-only validation for a genuinely mixed painted/plain Prusa plate.

These tests prove the native project keeps both sources. Production worker
admission remains closed until positive-E attribution is qualified separately.
"""
import io
import zipfile
from unittest import TestCase
from defusedxml import ElementTree as SafeET

from core.slicer_prusa_3mf import build_prusa_native_3mf
from core.slicer_prusa_wipe_tower import add_prusa_native_wipe_tower
from core.slicer_prusa_colour_project import build_prusa_multi_colour_candidate
from core.tests.test_slicer_prusa_machine_topology import ini
from scripts.prusa_generate_mmu_paint import fixture
from scripts.prusa_native_mixed_colour_research import mixed_plate
from slicer_worker.prusa_3mf_validation import (
    NS, COLOUR_FACET, validate_prusa_native_3mf,
)


class PrusaMixedPlateResearchTests(TestCase):
    def test_one_signed_painted_model_one_true_plain_model(self):
        raw, _, _, paint = fixture(include_paint=True)
        printer = ini("0.4,0.4,0.4,0.4,0.4", "1")
        left = {"asset_id": "painted", "x_mm": -35, "y_mm": 0, "z_mm": 0,
                "rotation_deg": 0, "scale_percent": 100, "colour_paint": paint}
        right = {"asset_id": "plain", "x_mm": 35, "y_mm": 0, "z_mm": 0,
                 "rotation_deg": 0, "scale_percent": 100}
        painted = build_prusa_multi_colour_candidate(
            [(left, raw), ({**left, "asset_id": "temporary", "x_mm": 35}, raw)],
            printer_ini=printer, colour_tool_indices={1: 1},
            bed_width=250, bed_depth=210)
        plain = build_prusa_native_3mf([(right, raw)],
                                       bed_width=250, bed_depth=210)
        candidate = mixed_plate(painted, plain)
        proof = validate_prusa_native_3mf(candidate, research_colour=True)
        self.assertEqual(proof["objects"], 2)
        self.assertEqual(proof["paint_channels"], ["slic3rpe:MmPaintingVersion"])
        with zipfile.ZipFile(io.BytesIO(candidate)) as archive:
            model = SafeET.fromstring(archive.read("3D/3dmodel.model"))
            resources = model.find(NS + "resources")
            self.assertEqual(len(resources), 2)
            painted_faces = resources[0].findall(
                ".//" + NS + "triangles/" + NS + "triangle")
            plain_faces = resources[1].findall(
                ".//" + NS + "triangles/" + NS + "triangle")
            self.assertTrue(any(COLOUR_FACET in face.attrib
                                for face in painted_faces))
            self.assertTrue(all(COLOUR_FACET not in face.attrib
                                for face in plain_faces))
            self.assertEqual(len(plain_faces), 12)
        # Inspect the genuine worker-source validator, not only the
        # research 3MF parser. It must identify T0-only geometry explicitly.
        from slicer_worker.prusa_multi_colour import inspect_prusa_multi_colour
        project = add_prusa_native_wipe_tower(candidate, x_mm=55, y_mm=150,
            rotation_deg=0, bed_width=250, bed_depth=210)
        signed = inspect_prusa_multi_colour(
            project, printer_ini=printer, tower=(55, 150, 0, 250, 210))
        self.assertEqual([row["tool"] for row in signed], [1, 0])
        self.assertFalse(signed[0].get("plain_model", False))
        self.assertTrue(signed[1]["plain_model"])

        # Placing the plain object first must not strip the global native
        # painting-version header from the later coloured ModelPart.
        swapped = build_prusa_multi_colour_candidate(
            [(right, raw), (left, raw)], printer_ini=printer,
            colour_tool_indices={1: 1}, bed_width=250, bed_depth=210)
        swapped = add_prusa_native_wipe_tower(
            swapped, x_mm=55, y_mm=150, rotation_deg=0,
            bed_width=250, bed_depth=210)
        reversed_sources = inspect_prusa_multi_colour(
            swapped, printer_ini=printer, tower=(55, 150, 0, 250, 210))
        self.assertEqual([row["tool"] for row in reversed_sources], [0, 1])
        self.assertTrue(reversed_sources[0]["plain_model"])

    def test_xl_plain_native_modifier_and_cavity_survive_painted_neighbour(self):
        from scripts.prusa_native_colour_composition_smoke import primitive
        from slicer_worker.prusa_multi_colour import inspect_prusa_multi_colour
        from core.slicer_profiles import SlicerProfileError
        source, _, _, paint = fixture(include_paint=True)
        xl=ini("0.4,0.4,0.4,0.4,0.4","0")
        mmu=ini("0.4,0.4,0.4,0.4,0.4","1")
        painted={"asset_id":"painted","x_mm":-35,"y_mm":0,
                 "z_mm":0,"rotation_deg":0,"scale_percent":100,
                 "colour_paint":paint}
        plain={"asset_id":"plain","x_mm":35,"y_mm":0,
               "z_mm":0,"rotation_deg":0,"scale_percent":100}
        paired={**plain,"modifier_volumes":[
            primitive("modifier",30),primitive("negative",40)]}
        compound=build_prusa_multi_colour_candidate(
            [(painted,source),(paired,source)],printer_ini=xl,
            colour_tool_indices={1:1},bed_width=360,
            bed_depth=360,model_tools=[1,3])
        compound_signed=inspect_prusa_multi_colour(
            compound,printer_ini=xl,tower=None)
        self.assertEqual([entry["tool"] for entry in compound_signed],[1,2])
        from slicer_worker.modifier_gcode_audit import modifier_bounds
        _boxes,roles=modifier_bounds(
            compound_signed[1]["volume_project"],"prusaslicer",
            include_kinds=True)
        self.assertEqual(roles,["modifier_part","negative_part"])
        overlapping={**plain,"modifier_volumes":[
            primitive("modifier",35),primitive("negative",35)]}
        overlapping_project=build_prusa_multi_colour_candidate(
            [(painted,source),(overlapping,source)],printer_ini=xl,
            colour_tool_indices={1:1},bed_width=360,
            bed_depth=360,model_tools=[1,3])
        from slicer_worker.runner import WorkerError
        with self.assertRaisesRegex(WorkerError,
                                    "independently painted|signed|invalid|source"):
            inspect_prusa_multi_colour(
                overlapping_project,printer_ini=xl,tower=None)
        layered_compound={**paired,"variable_layer_profile":{
            "version":1,"bands":[{"from_mm":4,"to_mm":16,"layer_mm":.12}]}}
        layered_project=build_prusa_multi_colour_candidate(
            [(painted,source),(layered_compound,source)],printer_ini=xl,
            colour_tool_indices={1:1},bed_width=360,
            bed_depth=360,model_tools=[1,3])
        layered_proof=inspect_prusa_multi_colour(
            layered_project,printer_ini=xl,tower=None)
        self.assertEqual(layered_proof[1]["tool"],2)
        self.assertEqual(layered_proof[1]["layer_bands"],[(4.,16.,.12)])
        self.assertIn("volume_project",layered_proof[1])
        indx=ini(",".join(["0.4"]*8),"0")
        indx_project=build_prusa_multi_colour_candidate(
            [(painted,source),(layered_compound,source)],
            printer_ini=indx,colour_tool_indices={1:1},
            bed_width=360,bed_depth=360,model_tools=[1,8])
        indx_proof=inspect_prusa_multi_colour(
            indx_project,printer_ini=indx,tower=None)
        self.assertEqual(indx_proof[1]["tool"],7)
        self.assertEqual(indx_proof[1]["layer_bands"],[(4.,16.,.12)])
        self.assertIn("volume_project",indx_proof[1])
        with self.assertRaises(SlicerProfileError):
            build_prusa_multi_colour_candidate(
                [(painted,source),(paired,source)],printer_ini=mmu,
                colour_tool_indices={1:1},bed_width=250,
                bed_depth=210,model_tools=[1,1])
        for role in ("modifier","negative"):
            with self.subTest(role=role):
                entry={**plain,"modifier_volumes":[primitive(role,35)]}
                project=build_prusa_multi_colour_candidate(
                    [(painted,source),(entry,source)],printer_ini=xl,
                    colour_tool_indices={1:1},bed_width=360,
                    bed_depth=360,model_tools=[1,3])
                signed=inspect_prusa_multi_colour(
                    project,printer_ini=xl,tower=None)
                self.assertEqual([row["tool"] for row in signed],[1,2])
                self.assertIn("volume_project",signed[1])
                from slicer_worker.modifier_gcode_audit import modifier_bounds
                bounds,kinds=modifier_bounds(
                    signed[1]["volume_project"],"prusaslicer",
                    include_kinds=True)
                self.assertEqual(len(bounds),1)
                self.assertEqual(kinds,[("modifier_part" if
                    role=="modifier" else "negative_part")])
                with self.assertRaises(SlicerProfileError):
                    build_prusa_multi_colour_candidate(
                        [(painted,source),(entry,source)],printer_ini=mmu,
                        colour_tool_indices={1:1},bed_width=250,
                        bed_depth=210,model_tools=[1,1])

    def test_independent_xl_plain_neighbour_keeps_explicit_t2_not_t0(self):
        from slicer_worker.prusa_multi_colour import inspect_prusa_multi_colour
        from core.slicer_profiles import SlicerProfileError
        raw, _, _, paint = fixture(include_paint=True)
        printer = ini("0.4,0.4,0.4,0.4,0.4", "0")
        left = {"asset_id":"painted","x_mm":-35,"y_mm":0,"z_mm":0,
                "rotation_deg":0,"scale_percent":100,"colour_paint":paint}
        right = {"asset_id":"plain","x_mm":35,"y_mm":0,"z_mm":0,
                 "rotation_deg":0,"scale_percent":100}
        project = build_prusa_multi_colour_candidate(
            [(left,raw),(right,raw)], printer_ini=printer,
            colour_tool_indices={1:1},bed_width=360,bed_depth=360,
            model_tools=[1,3])
        signed = inspect_prusa_multi_colour(
            project,printer_ini=printer,tower=None)
        self.assertEqual([row["tool"] for row in signed],[1,2])
        self.assertTrue(signed[1]["plain_model"])
        with zipfile.ZipFile(io.BytesIO(project)) as archive:
            config=SafeET.fromstring(archive.read(
                "Metadata/Slic3r_PE_model.config"))
        binding=config.findall("./object")[1].find("./volume/metadata[@key='extruder']")
        self.assertEqual(binding.get("value"),"3")
        layered={**right,"variable_layer_profile":{
            "version":1,"bands":[{"from_mm":4,"to_mm":16,"layer_mm":.12}]}}
        with_layers=build_prusa_multi_colour_candidate(
            [(left,raw),(layered,raw)],printer_ini=printer,
            colour_tool_indices={1:1},bed_width=360,bed_depth=360,
            model_tools=[1,3])
        signed_layers=inspect_prusa_multi_colour(
            with_layers,printer_ini=printer,tower=None)
        self.assertEqual(signed_layers[1]["tool"],2)
        self.assertEqual(signed_layers[1]["layer_bands"],[(4.,16.,.12)])
        self.assertEqual(signed_layers[0]["layer_bands"],[])
        indx=ini(",".join(["0.4"]*8),"0")
        eight=build_prusa_multi_colour_candidate(
            [(left,raw),(layered,raw)],printer_ini=indx,
            colour_tool_indices={1:1},bed_width=360,bed_depth=360,
            model_tools=[1,8])
        signed_eight=inspect_prusa_multi_colour(
            eight,printer_ini=indx,tower=None)
        self.assertEqual([row["tool"] for row in signed_eight],[1,7])
        self.assertEqual(signed_eight[1]["layer_bands"],[(4.,16.,.12)])
        # The worker never infers a painted swatch from the plain T2.
        self.assertFalse(signed[1].get("painted"))
        mmu=ini("0.4,0.4,0.4,0.4,0.4","1")
        with self.assertRaises(SlicerProfileError):
            build_prusa_multi_colour_candidate(
                [(left,raw),(right,raw)],printer_ini=mmu,
                colour_tool_indices={1:1},bed_width=250,bed_depth=210,
                model_tools=[1,3])
        with self.assertRaises(SlicerProfileError):
            build_prusa_multi_colour_candidate(
                [(left,raw),(right,raw)],printer_ini=printer,
                colour_tool_indices={1:1},bed_width=360,bed_depth=360,
                model_tools=[3,1])
