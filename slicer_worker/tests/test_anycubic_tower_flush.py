import math
from unittest import TestCase
from pathlib import Path
import runpy
import sys
from unittest.mock import patch


def project_four_tools(count):
    script = Path(__file__).resolve().parents[2] / "scripts"
    with patch.object(sys, "path", [str(script), *sys.path]):
        return runpy.run_path(str(script / "probe_anycubic_kobra_x_3mf.py"))["project_four_tools"](count)
from slicer_worker.anycubic_tower_flush import (
    map_native_tower_flush, source_tower_exclusions, validate_tower_flush_request,
    audit_native_tower_flush)
from slicer_worker.runner import WorkerError


class NativeTowerFlushTests(TestCase):
    def setUp(self):
        self.machine = {"printer_model": "Anycubic Kobra X", "nozzle_diameter": ["0.4"],
                        "single_extruder_multi_material": "1", "machine_start_gcode": "G28"}
        self.process = {"enable_prime_tower": "1", "prime_tower_width": "60",
                        "wipe_tower_x": ["120"], "wipe_tower_y": ["20"]}
        self.filaments = [{"filament_diameter": ["1.75"]}] * 2
        self.request = {"forward": 80, "reverse": 260, "multiplier": 1}
        self.project = project_four_tools(count=2)

    def test_mapping_preserves_source_profiles_and_macro(self):
        machine, process = map_native_tower_flush(
            self.machine, self.process, self.filaments, **self.request)
        self.assertEqual(machine["purge_in_prime_tower"], "1")
        self.assertEqual(machine["machine_start_gcode"], "G28")
        self.assertEqual(process["flush_volumes_matrix"], ["0", "80", "260", "0"])
        self.assertEqual(process["wipe_tower_x"], ["120"])
        self.assertNotIn("purge_in_prime_tower", self.machine)
        self.assertNotIn("flush_volumes_matrix", self.process)
        _, vector_process = map_native_tower_flush(self.machine, {**self.process,
            "enable_prime_tower":["1"], "flush_into_support":["0"]}, self.filaments, **self.request)
        self.assertEqual(vector_process["flush_volumes_matrix"], process["flush_volumes_matrix"])
        with self.assertRaises(WorkerError):
            map_native_tower_flush(self.machine, {**self.process, "flush_into_infill": "1"},
                                   self.filaments, **self.request)

    def test_exact_request_and_source_scope(self):
        self.assertEqual(validate_tower_flush_request(self.request), self.request)
        for change in ({"forward": 40}, {"reverse": 261}, {"multiplier": True},
                       {"forward": float("nan")}, {"extra": 1}):
            with self.subTest(change=change), self.assertRaises(WorkerError):
                validate_tower_flush_request({**self.request, **change})
        boxes, top = source_tower_exclusions(self.project)
        self.assertEqual(boxes, ((56.,74.,91.,109.), (96.,114.,91.,109.)))
        self.assertEqual(top, 20)
        with self.assertRaises(WorkerError):
            source_tower_exclusions(project_four_tools(3))

    def raw(self, *, second_forward=80, tag="Prime tower", x=120, y=20, stationary=False):
        e = lambda volume: volume / (math.pi * (.875 ** 2))
        lines = ["G90", "M83", "T0", "G1 Z2", f"G1 X{x} Y{y}"]
        for i, (tool, volume) in enumerate(((1,80),(0,260),(1,second_forward),(0,260))):
            lines += [f"T{tool}", f";TYPE:{tag}",
                      f"G1 {'E' if stationary else f'X{x+1+i} E'}{e(volume):.8f}"]
        return "\n".join(lines).encode()

    def test_every_transition_must_match_not_mean(self):
        samples = audit_native_tower_flush(self.raw(), self.project, **self.request)
        self.assertEqual({pair: len(values) for pair, values in samples.items()},
                         {(0,1): 2, (1,0): 2})
        for raw in (self.raw(second_forward=40), self.raw(tag="Outer wall"),
                    self.raw(x=65,y=100), self.raw(x=260), self.raw(stationary=True)):
            with self.subTest(raw=raw), self.assertRaises(WorkerError):
                audit_native_tower_flush(raw, self.project, **self.request)
