"""Anycubic native Kobra X profiles keep exact machine identity and user bed choices."""
import json
from types import SimpleNamespace

from django.test import SimpleTestCase

from core.slicer_execution import (
    _execution_printer_profile, SlicerExecutionError,
)


class AnycubicNativeProcessMappingTests(SimpleTestCase):
    def test_kobra_x_compatible_process_preserves_own_machine_identity(self):
        printer = SimpleNamespace(
            engine="anycubicslicernext",
            file_asset=SimpleNamespace(metadata={}),
        )
        machine = json.dumps({"name": "Anycubic Kobra X 0.4 nozzle"}).encode()
        process = json.dumps({
            "compatible_printers": ["Anycubic Kobra X 0.4 nozzle"]
        }).encode()
        self.assertEqual(_execution_printer_profile(printer, machine, process), machine)

    def test_unrelated_process_is_not_silently_assigned_to_kobra_x(self):
        printer = SimpleNamespace(
            engine="anycubicslicernext",
            file_asset=SimpleNamespace(metadata={}),
        )
        machine = json.dumps({"name": "Anycubic Kobra X 0.4 nozzle"}).encode()
        process = json.dumps({
            "compatible_printers": ["Anycubic Kobra S1 0.4 nozzle"]
        }).encode()
        with self.assertRaisesRegex(SlicerExecutionError, "does not recognise"):
            _execution_printer_profile(printer, machine, process)
