"""PostgreSQL races for Cura queue admission and the removal fence."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import monotonic, sleep
from unittest import skipUnless
from unittest.mock import patch
import uuid

from django.contrib.auth import get_user_model
from django.db import connection, connections, transaction
from django.test import TransactionTestCase

from core import slicer_cura_runtime as runtime
from core.models import CuraRuntimeGate, FileAsset, Printer, SliceJob
from core.slicer_execution import queue_draft


@skipUnless(connection.vendor == "postgresql", "requires PostgreSQL row locking")
class CuraRuntimeCoordinationTests(TransactionTestCase):
    version = "5.14.0"
    receipt = "a" * 64

    def setUp(self):
        self.user = get_user_model().objects.create_superuser(username="cura-runtime-owner")
        printer = Printer.objects.create(owner=self.user, name="Test printer")
        asset = FileAsset.objects.create(owner=self.user, category="mesh", name="Test source")
        self.job = SliceJob.objects.create(
            owner=self.user, printer=printer, input_asset=asset, engine="cura",
            engine_version=self.version, printer_preset="creality_ender3", nozzle_mm="0.40",
            settings={"cura_offline": {"receipt": self.receipt}},
        )

    def _spawn(self, pool, call):
        ready = Event()
        pids = []

        def run():
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET lock_timeout = '8s'")
                    cursor.execute("SELECT pg_backend_pid()")
                    pids.append(cursor.fetchone()[0])
                ready.set()
                return call()
            finally:
                connections.close_all()

        task = pool.submit(run)
        self.assertTrue(ready.wait(5), "database connection did not start")
        return task, pids[0]

    def _assert_waiting_on_lock(self, pid):
        deadline = monotonic() + 5
        while monotonic() < deadline:
            with connection.cursor() as cursor:
                cursor.execute("SELECT wait_event_type FROM pg_stat_activity WHERE pid = %s", [pid])
                row = cursor.fetchone()
            if row == ("Lock",):
                return
            sleep(0.01)
        self.fail("the competing transaction did not wait on the gate")

    def _queue(self):
        # Exercise the real queue transaction, not Celery dispatch or mesh admission.
        with (patch("core.slicer_execution.verified_installation"),
              patch("core.slicer_execution.validate_scheduling"),
              patch("core.slicer_cura_preview_api._approved_plate", return_value=(self.receipt, {})),
              patch("core.tasks.execute_slice_job_task.apply_async") as enqueue):
            try:
                return queue_draft(self.job.pk, self.user)
            except runtime.CuraRuntimeConflict:
                enqueue.assert_not_called()
                raise

    def test_queue_first_blocks_removal_after_commit_including_first_gate_creation(self):
        with ThreadPoolExecutor(max_workers=1) as pool:
            with transaction.atomic():
                self.assertEqual(self._queue().status, "queued")
                remove, pid = self._spawn(pool, lambda: runtime.begin_cura_removal(self.version, self.receipt))
                self._assert_waiting_on_lock(pid)
            with self.assertRaisesRegex(runtime.CuraRuntimeConflict, "queued or running"):
                remove.result(timeout=5)
        self.assertIsNone(CuraRuntimeGate.objects.get(version=self.version).removal_token)

    def test_removal_first_blocks_queue_after_commit(self):
        entered, release = Event(), Event()
        guard = runtime._locked_gate

        def hold_removal_lock(version):
            gate = guard(version)
            entered.set()
            if not release.wait(8):
                raise RuntimeError("removal test was not released")
            return gate

        with ThreadPoolExecutor(max_workers=2) as pool:
            # Patch only the removal call to hold the gate until another
            # connection has attempted to obtain the same real row lock.
            def remove_with_pause():
                return runtime.begin_cura_removal(self.version, self.receipt)

            with patch.object(runtime, "_locked_gate",
                              side_effect=lambda version: guard(version) if entered.is_set()
                              else hold_removal_lock(version)):
                remove, _ = self._spawn(pool, remove_with_pause)
                try:
                    self.assertTrue(entered.wait(5))
                    queue, pid = self._spawn(pool, self._queue)
                    self._assert_waiting_on_lock(pid)
                finally:
                    release.set()
                token = remove.result(timeout=5)
                with self.assertRaisesRegex(runtime.CuraRuntimeConflict, "pending"):
                    queue.result(timeout=5)
        self.job.refresh_from_db()
        self.assertEqual(self.job.status, "draft")
        self.assertEqual(runtime.pending_cura_removal(self.version), (self.receipt, token))

    def test_only_matching_version_running_jobs_block_and_pending_token_survives(self):
        self.job.status = "running"
        self.job.save()
        with self.assertRaisesRegex(runtime.CuraRuntimeConflict, "queued or running"):
            runtime.begin_cura_removal(self.version, self.receipt)
        other_token = runtime.begin_cura_removal("5.15.0", self.receipt)
        runtime.finish_cura_removal("5.15.0", other_token, self.receipt)
        self.job.status = "completed"
        self.job.save()
        token = runtime.begin_cura_removal(self.version, self.receipt)
        with self.assertRaisesRegex(runtime.CuraRuntimeConflict, "already pending"):
            runtime.begin_cura_removal(self.version, self.receipt)
        with self.assertRaisesRegex(runtime.CuraRuntimeConflict, "no longer matches"):
            runtime.finish_cura_removal(self.version, uuid.uuid4(), self.receipt)
        with ThreadPoolExecutor(max_workers=1) as pool:
            status, _ = self._spawn(pool, lambda: runtime.pending_cura_removal(self.version))
            self.assertEqual(status.result(timeout=5), (self.receipt, token))
        with self.assertRaisesRegex(runtime.CuraRuntimeConflict, "no longer matches"):
            runtime.finish_cura_removal(self.version, token, "b" * 64)
        self.assertEqual(runtime.pending_cura_removal(self.version), (self.receipt, token))
        runtime.finish_cura_removal(self.version, token, self.receipt)
        self.assertIsNone(runtime.pending_cura_removal(self.version))
