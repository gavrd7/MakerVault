from unittest import TestCase
from core.slicer_prusa3_stock import (
    VERSION, descriptor, encode_descriptor, decode_descriptor, reference_token,
    parse_reference, source_scope, stock_choices, stock_job_request,
)


class Prusa3StockProfileTests(TestCase):
    def setUp(self):
        self.printer = "Prusa MK4S MMU3 0.4"
        self.catalogue = {"version":VERSION, "printers":[self.printer,"Prusa MK4S 0.4 HF"],
            "printer":self.printer, "processes":[
                {"name":"0.20mm STRUCTURAL","tools":["no tool"],"materials":["PLA","PETG"]},
                {"name":"0.15mm","tools":["one","two"],"materials":["PLA"]}]}

    def test_stock_references_are_canonical_and_version_scoped(self):
        choices = stock_choices(self.catalogue,"process",self.printer)
        self.assertEqual(len(choices),1)
        value = choices[0]
        self.assertEqual(decode_descriptor(encode_descriptor(value)), value)
        self.assertEqual(parse_reference(reference_token(value)), value)
        self.assertNotEqual(source_scope(value),source_scope(descriptor("process",value["name"],"Other printer","no tool")))
        for bad in ("stock:bad", "https://example.com/file", reference_token(value)+"="):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse_reference(bad)
        with self.assertRaises(ValueError):
            descriptor("process","--help",self.printer,"no tool")

    def test_native_controls_and_mismatched_printer_refused(self):
        printer = descriptor("printer",self.printer,self.printer)
        process = stock_choices(self.catalogue,"process",self.printer)[0]
        filament = stock_choices(self.catalogue,"filament",self.printer)[0]
        request = stock_job_request(printer,filament,process,
                                    {"layer_height":0.24,"wall_loops":3,"sparse_infill_density":20})
        self.assertEqual(request["controls"],{"layer_height":0.24,"perimeters":3,"fill_density":20})
        for bad in ({"post_process":"command"},{"wall_loops":True},{"layer_height":float("nan")}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                stock_job_request(printer,filament,process,bad)
        with self.assertRaises(ValueError):
            stock_job_request(printer,descriptor("filament","PLA","Other printer"),process,{})
