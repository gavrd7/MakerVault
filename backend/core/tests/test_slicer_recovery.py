from datetime import timedelta
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from core.models import FileAsset, Printer, SliceJob
from core.slicer_execution import reconcile_stale_jobs, process_queued_job


class SliceJobRecoveryTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user(username="recovery-owner", password="unused")
        self.asset = FileAsset.objects.create(owner=user, name="test.stl", category="mesh")
        self.printer = Printer.objects.create(owner=user, name="Test", model="Generic")
        self.owner = user

    def create_job(self, status, minutes):
        job = SliceJob.objects.create(
            owner=self.owner, input_asset=self.asset, printer=self.printer,
            engine="orcaslicer", engine_version="test", nozzle_mm="0.40",
            printer_preset="machine", filament_preset="material", process_preset="process",
            status=status,
        )
        SliceJob.objects.filter(pk=job.pk).update(
            updated_at=timezone.now() - timedelta(minutes=minutes),
        )
        job.refresh_from_db()
        return job

    def test_overdue_only_becomes_stale_without_requeue_or_print(self):
        queued = self.create_job("queued", 45)
        active = self.create_job("running", 10)
        abandoned = self.create_job("running", 30)
        draft = self.create_job("draft", 60)
        result = reconcile_stale_jobs()
        self.assertEqual(result, {"queued": 1, "running": 1})
        for job, expected in (
            (queued, "stale"), (active, "running"),
            (abandoned, "stale"), (draft, "draft"),
        ):
            job.refresh_from_db()
            self.assertEqual(job.status, expected)
        self.assertEqual(process_queued_job(queued.pk)["status"], "skipped")
        self.assertEqual(reconcile_stale_jobs(), {"queued": 0, "running": 0})

    @patch("core.slicer_resource_budget.effective_cpu_count", return_value=1)
    def test_low_power_multimodel_job_is_not_stale_before_adaptive_deadline(self, _):
        job = self.create_job("running", 30)
        job.settings = {"plate_objects": [{} for _ in range(20)]}
        job.save(update_fields=["settings"])
        SliceJob.objects.filter(pk=job.pk).update(
            updated_at=timezone.now() - timedelta(minutes=30))
        self.assertEqual(reconcile_stale_jobs()["running"], 0)
        job.refresh_from_db()
        self.assertEqual(job.status, "running")
        SliceJob.objects.filter(pk=job.pk).update(
            updated_at=timezone.now() - timedelta(minutes=65))
        self.assertEqual(reconcile_stale_jobs()["running"], 1)
        job.refresh_from_db()
        self.assertEqual(job.status, "stale")

    def test_reconciliation_limit_is_validated(self):
        from core.slicer_execution import SlicerExecutionError
        for invalid in (0, -1, 1001, None):
            with self.subTest(value=invalid), self.assertRaises(SlicerExecutionError):
                reconcile_stale_jobs(limit=invalid)

    def test_phase_updates_do_not_fake_percentage_or_change_recovery_clock(self):
        from core.slicer_progress import IN_WORKER, VALIDATING, report_phase

        job = self.create_job("running", 24)
        updated = job.updated_at
        for phase in (IN_WORKER, VALIDATING):
            report_phase(job.pk, phase)
            job.refresh_from_db()
            self.assertEqual(job.message, phase)
            self.assertEqual(job.updated_at, updated)
            self.assertEqual(job.progress, 0)
        for status in ("queued", "cancelled", "failed", "completed", "stale"):
            with self.subTest(status=status):
                SliceJob.objects.filter(pk=job.pk).update(status=status, message="Retained")
                report_phase(job.pk, VALIDATING)
                job.refresh_from_db()
                self.assertEqual(job.message, "Retained")

    def test_phase_is_visible_only_to_job_owner(self):
        from core.slicer_progress import IN_WORKER, report_phase

        job = self.create_job("running", 0)
        report_phase(job.pk, IN_WORKER)
        route = "/api/printing/slicer/jobs/"
        self.client.force_login(self.owner)
        for payload in (self.client.get(route).json()["jobs"][0],
                        self.client.get(route + str(job.pk) + "/").json()["job"]):
            self.assertEqual(payload["message"], IN_WORKER)
            phase = payload["progress_phase"]
            self.assertEqual((phase["stage"], phase["stage_count"]), (3, 4))
            self.assertIsInstance(phase["elapsed_seconds"], int)
            self.assertGreaterEqual(phase["elapsed_seconds"], 0)
        other = get_user_model().objects.create_user(username="recovery-other")
        self.client.force_login(other)
        self.assertEqual(self.client.get(route).json()["jobs"], [])
        self.assertEqual(self.client.get(route + str(job.pk) + "/").status_code, 404)
