import unittest
from slicer_worker.prusa3_stock_profiles import (
    Prusa3ProfileError, StockSelection, stock_selection, controlled_cli_options, parse_stock_slice_request
)

class TestPrusa3StockProfiles(unittest.TestCase):
    def setUp(self):
        self.models = {"printer_models":[{"technology":"FFF","variants":[{"printer_profiles":[
            {"name":"MK4S 0.4","extruders_cnt":1}]}]}]}
        self.options = {"print_profiles":[{"name":"0.20 STRUCTURAL","tool_print_profiles":["No tool"],
                                          "filament_profiles":["PLA"]}]}
        self.selection = StockSelection("MK4S 0.4","0.20 STRUCTURAL","No tool","PLA")

    def test_exact_native_names(self):
        self.assertEqual(stock_selection(self.models,self.options,self.selection),self.selection)
        for material in ("Other", "--save", "PLA,PLA", "PLA\n"):
            with self.assertRaises(Prusa3ProfileError):
                stock_selection(self.models,self.options,
                                StockSelection("MK4S 0.4","0.20 STRUCTURAL","No tool",material))

    def test_bounded_controls(self):
        self.assertEqual(controlled_cli_options(layer_height=.24,perimeters=3,fill_density=20),
                         ("--layer-height","0.24","--perimeters","3","--fill-density","20%"))
        for params in ({"perimeters":True},{"perimeters":1.5},{"fill_density":101},
                       {"layer_height":"--output"},{"layer_height":float("nan")}):
            with self.assertRaises(Prusa3ProfileError):
                controlled_cli_options(**params)

    def test_version_specific_request_rejects_legacy_and_raw_config(self):
        request={"version":"3.0.0-beta1","printer":"MK4S 0.4","process":"0.20 STRUCTURAL",
                 "tool":"No tool","material":"PLA","controls":{"layer_height":.24}}
        self.assertEqual(parse_stock_slice_request(request),(self.selection,{"layer_height":.24}))
        for change in ({"version":"2.9.8"},{"config":"raw ini"},{"controls":{"post_process":"x"}}):
            with self.assertRaises(Prusa3ProfileError):
                parse_stock_slice_request({**request,**change})
