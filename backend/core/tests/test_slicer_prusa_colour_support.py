"""Strict MakerVault source-to-native Prusa colour/support adapter tests."""
import io
import zipfile
from unittest import TestCase
from xml.etree import ElementTree as ET

from defusedxml import ElementTree as SafeET

from core.slicer_prusa_colour_project import build_prusa_colour_candidate
from scripts.prusa_generate_support_overhang import cantilever, support_mask
from scripts.prusa_native_mmu_colour_support_research import paint_front
from slicer_worker.prusa_colour_support import (
    qualified_prusa_colour_support, audit_prusa_colour_support_gcode,
    SUPPORT, HEADER)
from slicer_worker.prusa_material_validation import MODEL, PAINT
from slicer_worker.runner import WorkerError


PRINTER=(b"bed_shape = 0x0,250x0,250x210,0x210\n"
         b"nozzle_diameter = 0.4,0.4,0.4,0.4,0.4\n"
         b"single_extruder_multi_material = 1\n")


def project(*, support=True):
    mesh=cantilever()
    item={"asset_id":"signed-support-cantilever",
          "x_mm":0,"y_mm":0,"z_mm":0,
          "rotation_deg":0,"scale_percent":100,
          "colour_paint":paint_front(mesh)}
    if support:
        item["support_paint"]=support_mask(mesh)
    return build_prusa_colour_candidate(
        item,mesh,printer_ini=PRINTER,colour_tool_indices={1:1},
        bed_width=250,bed_depth=210,
        research_compound=support)


def corrupt(data, edit):
    output=io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(
            output,"w",compression=zipfile.ZIP_DEFLATED) as dst:
        for path in src.namelist():
            raw=src.read(path)
            if path==MODEL:
                root=SafeET.fromstring(raw)
                edit(root)
                raw=ET.tostring(root,encoding="utf-8")
            dst.writestr(path,raw)
    return output.getvalue()


class NativePrusaColourSupportTests(TestCase):
    def test_signed_mmu_colour_support_reuses_native_channels(self):
        combined=project()
        footprint=qualified_prusa_colour_support(combined)
        self.assertEqual(len(footprint),5)
        self.assertGreater(footprint[1]-footprint[0],5)
        self.assertGreater(footprint[3]-footprint[2],5)
        self.assertFalse(qualified_prusa_colour_support(project(support=False)))
        with self.assertRaises(WorkerError):
            audit_prusa_colour_support_gcode(
                b";TYPE:Support material\nG1 X12 Y12 E10\n",combined)

    def test_multi_model_support_ignores_other_tools_off_model_but_not_inside(self):
        source=project()
        left,right,bottom,top,height=qualified_prusa_colour_support(source)
        x=(left+right)/2
        y=(bottom+top)/2
        commands=["G90","M83","T0",";TYPE:Support material"]
        for layer in (1.,2.,3.):
            commands.append(f"G0 X{x-1:.3f} Y{y:.3f} Z{layer}")
            for index in range(10):
                commands.append(
                    f"G1 X{x-1+(index+1)*.2:.3f} Y{y:.3f} E.02")
        data=("\n".join(commands)+"\n").encode()
        audit_prusa_colour_support_gcode(data,source)
        neighbour=data+b"T2\n;TYPE:Support material\nG0 X190 Y190 Z3\nG1 X190.2 Y190 E.02\n"
        audit_prusa_colour_support_gcode(
            neighbour,source,model_local=True,allowed_tools=(0,1,2))
        with self.assertRaises(WorkerError):
            audit_prusa_colour_support_gcode(neighbour,source)
        # Native support may use another authenticated MMU filament:
        # the paint enforcer requests geometry rather than a material slot.
        alternate=data+(
            f"T2\n;TYPE:Support material\nG0 X{x:.3f} Y{y:.3f} Z3\n"
            f"G1 X{x+.2:.3f} Y{y:.3f} E.02\n").encode()
        audit_prusa_colour_support_gcode(
            alternate,source,model_local=True,allowed_tools=(0,1,2))
        with self.assertRaises(WorkerError):
            audit_prusa_colour_support_gcode(
                alternate,source,model_local=True,allowed_tools=(0,1))

    def test_mutated_support_header_and_overlapping_colour_are_refused(self):
        valid=project()
        def broken_header(root):
            node=next(n for n in root.iter()
                      if n.get("name")==HEADER)
            node.text="999"
        with self.assertRaises(WorkerError):
            qualified_prusa_colour_support(corrupt(valid,broken_header))
        def overlap(root):
            face=next(n for n in root.iter() if n.get(PAINT)=="8")
            face.set(SUPPORT,"4")
        with self.assertRaises(WorkerError):
            qualified_prusa_colour_support(corrupt(valid,overlap))
