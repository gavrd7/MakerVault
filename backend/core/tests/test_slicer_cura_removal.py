from unittest.mock import patch
import uuid

from django.test import SimpleTestCase, TransactionTestCase

from core import slicer_cura_removal as removal, slicer_cura_runtime as runtime
from core.models import CuraRuntimeGate
from core.slicer_engine_installer_client import EngineInstallerUnavailable


class CuraRemovalProtocolTests(SimpleTestCase):
    def setUp(self):
        self.token = uuid.uuid4()
        self.receipt = "a" * 64
        self.identity = {"version": "5.14.0", "receipt": self.receipt,
                         "token": str(self.token)}
        self.inventory = {"engine": "cura", "status": "preview_only", "versions": [
            {"version": "5.14.0", "status": "baseline_qualified",
             "candidate_only": True, "source_receipt_sha256": self.receipt}]}

    def test_fence_precedes_mutation(self):
        with patch.object(removal, "begin_cura_removal", return_value=self.token) as begin, \
             patch.object(removal, "finish_cura_removal") as finish, \
             patch.object(removal, "installer_request") as ipc:
            def exchange(method, endpoint, payload):
                if endpoint == "/cura-profiles":
                    return self.inventory
                begin.assert_called_once_with("5.14.0", self.receipt)
                self.assertEqual(payload, self.identity)
                return {**self.identity, "status": "removed"}
            ipc.side_effect = exchange
            removal.remove_version("5.14.0")
            finish.assert_called_once_with("5.14.0", self.token, self.receipt)

    def test_unknown_or_pending_retains_fence(self):
        for status in ("unknown", "pending"):
            with self.subTest(status=status), \
                 patch.object(removal, "pending_cura_removal", return_value=(self.receipt, self.token)), \
                 patch.object(removal, "finish_cura_removal") as finish, \
                 patch.object(removal, "installer_request", return_value={**self.identity, "status": status}) as ipc:
                removal.reconcile_version("5.14.0")
                ipc.assert_called_once_with("POST", "/cura-removal-status", self.identity)
                finish.assert_not_called()

    def test_mismatched_identity_never_releases_fence(self):
        for update in ({"token": str(uuid.uuid4())}, {"receipt": "b" * 64}, {"version": "5.15.0"}):
            with self.subTest(update=update), \
                 patch.object(removal, "pending_cura_removal", return_value=(self.receipt, self.token)), \
                 patch.object(removal, "finish_cura_removal") as finish, \
                 patch.object(removal, "installer_request", return_value={
                     **self.identity, **update, "status": "removed"}):
                with self.assertRaises(EngineInstallerUnavailable):
                    removal.reconcile_version("5.14.0")
                finish.assert_not_called()

    def test_timeout_retains_fence(self):
        with patch.object(removal, "begin_cura_removal", return_value=self.token), \
             patch.object(removal, "finish_cura_removal") as finish, \
             patch.object(removal, "installer_request", side_effect=[
                 self.inventory, EngineInstallerUnavailable("timeout")]):
            with self.assertRaises(EngineInstallerUnavailable):
                removal.remove_version("5.14.0")
            finish.assert_not_called()


class CuraRemovalPersistenceTests(TransactionTestCase):
    """Use real transactions on the local test DB; PostgreSQL races are separate."""
    version = "5.14.0"
    receipt = "a" * 64

    def setUp(self):
        vendor_gate = patch.object(runtime, "_require_postgresql")
        vendor_gate.start()
        self.addCleanup(vendor_gate.stop)

    def test_timeout_reconciliation_reads_original_receipt_from_the_database(self):
        inventory = {"engine": "cura", "status": "preview_only", "versions": [
            {"version": self.version, "status": "baseline_qualified",
             "candidate_only": True, "source_receipt_sha256": self.receipt}]}

        def lose_mutation_ack(method, endpoint, payload):
            if endpoint == "/cura-profiles":
                return inventory
            self.assertEqual(endpoint, "/cura-remove")
            self.assertEqual(runtime.pending_cura_removal(self.version), (payload["receipt"], uuid.UUID(payload["token"])))
            raise EngineInstallerUnavailable("timeout")

        with patch.object(removal, "installer_request", side_effect=lose_mutation_ack):
            with self.assertRaises(EngineInstallerUnavailable):
                removal.remove_version(self.version)
        gate = CuraRuntimeGate.objects.get(version=self.version)
        self.assertEqual(gate.removal_receipt, self.receipt)
        identity = {"version": self.version, "receipt": self.receipt, "token": str(gate.removal_token)}
        # A subsequent request has only the version. It must not consult
        # today's inventory or send another mutation after an uncertain result.
        with patch.object(removal, "installer_request",
                          return_value={**identity, "status": "removed"}) as ipc:
            self.assertEqual(removal.reconcile_version(self.version)["status"], "removed")
            ipc.assert_called_once_with("POST", "/cura-removal-status", identity)
        gate.refresh_from_db()
        self.assertIsNone(gate.removal_token)
        self.assertIsNone(gate.removal_receipt)
        with patch.object(removal, "installer_request") as ipc:
            self.assertIsNone(removal.reconcile_version(self.version))
            ipc.assert_not_called()

    def test_stale_confirmation_cannot_release_new_fence_for_the_same_version(self):
        old_token = runtime.begin_cura_removal(self.version, self.receipt)
        runtime.finish_cura_removal(self.version, old_token, self.receipt)
        new_receipt = "b" * 64
        new_token = runtime.begin_cura_removal(self.version, new_receipt)
        for token, receipt in ((old_token, self.receipt), (new_token, self.receipt)):
            with self.assertRaises(runtime.CuraRuntimeConflict):
                runtime.finish_cura_removal(self.version, token, receipt)
        self.assertEqual(runtime.pending_cura_removal(self.version), (new_receipt, new_token))

    def test_legacy_token_without_receipt_remains_fenced_without_installer_call(self):
        token = uuid.uuid4()
        CuraRuntimeGate.objects.create(version=self.version, removal_token=token)
        with patch.object(removal, "installer_request") as ipc:
            with self.assertRaisesRegex(runtime.CuraRuntimeConflict, "lacks its original receipt"):
                removal.reconcile_version(self.version)
            ipc.assert_not_called()
        self.assertEqual(CuraRuntimeGate.objects.get(version=self.version).removal_token, token)

    def test_invalid_receipt_does_not_create_a_fence(self):
        with self.assertRaisesRegex(runtime.CuraRuntimeConflict, "Invalid Cura removal receipt"):
            runtime.begin_cura_removal(self.version, "not-a-source-receipt")
        self.assertFalse(CuraRuntimeGate.objects.exists())
