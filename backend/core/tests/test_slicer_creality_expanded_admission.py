"""Expanded Creality slicing requires selected printer ownership and loaded slots."""

from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase

from core.models import Printer, PrinterFilamentSlot
from core.slicer_material_routing import MaterialRoutingError
from core.slicer_multimaterial_execution import _expanded_creality_plate


class CrealityExpandedAdmissionTests(TestCase):
    def setUp(self):
        owner = get_user_model().objects.create_user("expanded-creality-owner")
        guest = get_user_model().objects.create_user("expanded-creality-other")
        self.printer = Printer.objects.create(owner=owner, name="K2", model="Creality K2")
        self.foreign = Printer.objects.create(owner=guest, name="K2", model="Creality K2")
        self.slots = [PrinterFilamentSlot.objects.create(
            printer=self.printer, system="creality_cfs", slot_index=index, is_loaded=True)
            for index in range(4)]
        self.job = SimpleNamespace(
            printer_id=self.printer.pk, owner_id=owner.pk, printer_profile=object(),
            engine_version="7.3.1")
        self.settings = {"plate_objects": [{"material_slot": {
            "slot_id": str(slot.pk), "slot_index": slot.slot_index,
            "printer_id": str(self.printer.pk)}} for slot in self.slots]}
        for target, value in (
                ("slicer_creality_expanded.expanded_creality_policy", True),
                ("slicer_bed_dimensions.trusted_plate_dimensions", (260, 260)),
                ("slicer_native_resolution.resolved_native_profile", b"{}")):
            mock = patch("core." + target, return_value=value)
            mock.start()
            self.addCleanup(mock.stop)

    def test_distinct_loaded_slots_on_owned_printer(self):
        self.assertTrue(_expanded_creality_plate(self.job, self.settings))
        self.slots[0].is_loaded = False
        self.slots[0].save(update_fields=["is_loaded"])
        with self.assertRaisesRegex(MaterialRoutingError, "loaded CFS"):
            _expanded_creality_plate(self.job, self.settings)

    def test_foreign_rows_cannot_be_pretended_to_belong_to_selected_printer(self):
        slot = PrinterFilamentSlot.objects.create(
            printer=self.foreign, system="creality_cfs", is_loaded=True)
        self.settings["plate_objects"][0]["material_slot"]["slot_id"] = str(slot.pk)
        with self.assertRaisesRegex(MaterialRoutingError, "loaded CFS"):
            _expanded_creality_plate(self.job, self.settings)

    def test_four_parts_share_three_owned_slots_without_requiring_the_unused_slot(self):
        slot = self.settings["plate_objects"][0]["material_slot"]
        self.settings["plate_objects"][3]["material_slot"] = slot
        self.slots[3].is_loaded = False
        self.slots[3].save(update_fields=["is_loaded"])
        self.assertTrue(_expanded_creality_plate(self.job, self.settings))
        self.settings["plate_objects"][1]["material_slot"] = slot
        with self.assertRaisesRegex(MaterialRoutingError, "qualified number"):
            _expanded_creality_plate(self.job, self.settings)

    def test_custom_flushing_is_rejected(self):
        self.settings["flush_settings"] = {"multiplier": 1.5}
        with self.assertRaisesRegex(MaterialRoutingError, "native flushing"):
            _expanded_creality_plate(self.job, self.settings)
