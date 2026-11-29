"""Proof that semantic validation views never erase native input channels."""
import io
import unittest
import zipfile
try:
    from defusedxml import ElementTree as SafeET
    from slicer_worker.prusa_semantic_view import semantic_view, CORE, NATIVE, MODEL
    NATIVE_PRUSA_AVAILABLE=True
except ModuleNotFoundError as exc:
    if exc.name!="defusedxml":
        raise
    NATIVE_PRUSA_AVAILABLE=False


def signed_project():
    xml=('<?xml version="1.0" encoding="utf-8"?>'
         '<model xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" '
         'xmlns:sn="http://schemas.slic3r.org/3mf/2017/06">'
         '<metadata name="slic3rpe:MmPaintingVersion">2</metadata>'
         '<metadata name="slic3rpe:FdmSupportsPaintingVersion">2</metadata>'
         '<metadata name="slic3rpe:SeamPaintingVersion">2</metadata>'
         '<metadata name="slic3rpe:FuzzySkinPaintingVersion">2</metadata>'
         '<resources><object id="1"><mesh><triangles>'
         '<triangle v1="0" v2="1" v3="2" sn:mmu_segmentation="8" '
         'sn:custom_supports="4" sn:custom_seam="4" sn:fuzzy_skin="4"/>'
         '</triangles></mesh></object></resources></model>').encode()
    output=io.BytesIO()
    with zipfile.ZipFile(output,"w",compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(MODEL,xml)
        archive.writestr("Metadata/Slic3r_PE_model.config","<config/>")
    return output.getvalue()


@unittest.skipUnless(NATIVE_PRUSA_AVAILABLE, "Prusa native XML dependency is not installed")
class NativeSemanticViewTests(unittest.TestCase):
    def test_each_channel_retains_colour_without_rewriting_original(self):
        original=signed_project()
        for selected in ("support","seam","fuzzy"):
            with self.subTest(selected=selected):
                filtered=semantic_view(original,selected)
                with zipfile.ZipFile(io.BytesIO(filtered)) as archive:
                    model=SafeET.fromstring(archive.read(MODEL))
                metadata={node.get("name") for node in model.findall(CORE+"metadata")}
                attributes=model.find("./"+CORE+"resources/"+CORE+"object/"+
                                      CORE+"mesh/"+CORE+"triangles/"+CORE+"triangle").attrib
                self.assertEqual(attributes[NATIVE+"mmu_segmentation"],"8")
                for channel,(header,attr) in (
                    ("support",("slic3rpe:FdmSupportsPaintingVersion",NATIVE+"custom_supports")),
                    ("seam",("slic3rpe:SeamPaintingVersion",NATIVE+"custom_seam")),
                    ("fuzzy",("slic3rpe:FuzzySkinPaintingVersion",NATIVE+"fuzzy_skin"))):
                    self.assertEqual(header in metadata,channel==selected)
                    self.assertEqual(attr in attributes,channel==selected)
        with zipfile.ZipFile(io.BytesIO(original)) as archive:
            source=archive.read(MODEL)
        self.assertIn(b"custom_supports",source)
        self.assertIn(b"custom_seam",source)
        self.assertIn(b"fuzzy_skin",source)

    def test_single_channel_is_identity_and_invalid_archives_remain_for_original_auditors(self):
        original=signed_project()
        one=semantic_view(original,"support")
        self.assertIs(one,semantic_view(one,"support"))
        self.assertEqual(semantic_view(b"test-only-opaque", "seam"),b"test-only-opaque")


if __name__=="__main__":
    unittest.main()
