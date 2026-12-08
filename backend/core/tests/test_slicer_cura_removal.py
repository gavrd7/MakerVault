from unittest.mock import patch
import uuid

from django.test import SimpleTestCase

from core import slicer_cura_removal as removal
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
                begin.assert_called_once_with("5.14.0")
                self.assertEqual(payload, self.identity)
                return {**self.identity, "status": "removed"}
            ipc.side_effect = exchange
            removal.remove_version("5.14.0")
            finish.assert_called_once_with("5.14.0", self.token)

    def test_unknown_or_pending_retains_fence(self):
        for status in ("unknown", "pending"):
            with self.subTest(status=status), \
                 patch.object(removal, "finish_cura_removal") as finish, \
                 patch.object(removal, "installer_request", return_value={**self.identity, "status": status}) as ipc:
                removal.reconcile_version("5.14.0", self.receipt, self.token)
                ipc.assert_called_once_with("POST", "/cura-removal-status", self.identity)
                finish.assert_not_called()

    def test_mismatched_token_never_releases_fence(self):
        with patch.object(removal, "finish_cura_removal") as finish, \
             patch.object(removal, "installer_request", return_value={
                 **self.identity, "token": str(uuid.uuid4()), "status": "removed"}):
            with self.assertRaises(EngineInstallerUnavailable):
                removal.reconcile_version("5.14.0", self.receipt, self.token)
            finish.assert_not_called()

    def test_timeout_retains_fence(self):
        with patch.object(removal, "begin_cura_removal", return_value=self.token), \
             patch.object(removal, "finish_cura_removal") as finish, \
             patch.object(removal, "installer_request", side_effect=[
                 self.inventory, EngineInstallerUnavailable("timeout")]):
            with self.assertRaises(EngineInstallerUnavailable):
                removal.remove_version("5.14.0")
            finish.assert_not_called()
