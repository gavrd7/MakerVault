"""Loopback transport for test-only signed Cura profile and worker handlers."""
import base64
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
import os
from pathlib import Path
import secrets
from threading import Thread
from unittest.mock import patch


@contextmanager
def loopback(handler):
    # These test-only listeners cannot reach a deployment or expose
    # worker/installer operations beyond the handler's explicit surface.
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_address[1]}"
        finally:
            server.shutdown()
            thread.join(timeout=5)


@contextmanager
def native_transport(recipe, *, manager_status=False, catalogue_only=False):
    from core import slicer_engine_installer_client as installer
    from core.slicer_cura_preview_contract import PREVIEW_PATH
    from slicer_worker import combined_service, cura_preview_service as worker
    from slicer_worker import engine_installer_service, service
    from slicer_worker.cura_placed_plate import signed_cura_plate
    from slicer_worker.cura_version_store import read_qualified_cura_version

    store = Path(os.environ["MAKERVAULT_CURA_TEST_STORE"])
    runtime, qualification = read_qualified_cura_version(store, recipe["version"])
    receipt = qualification["source_receipt_sha256"]
    plate = None if catalogue_only else signed_cura_plate(runtime, recipe["version"], recipe["machine"], receipt=receipt)
    native_output = []

    class PreviewOnlyHandler(service.Handler):
        def do_GET(self):
            if self.path == "/health":
                return self._json(200, {"ready": False, "engines": {}})
            return self._json(404, {"error": "Not found."})

        def do_POST(self):
            if self.path == PREVIEW_PATH and not catalogue_only:
                return super().do_POST()
            return self._json(404, {"error": "Not found."})

        def _json(self, status, data):
            if status == 200 and self.path == PREVIEW_PATH:
                native_output.append(base64.b64decode(data["gcode"], validate=True))
            return super()._json(status, data)

    class ProfileOnlyHandler(engine_installer_service.Handler):
        def do_GET(self):
            if manager_status and self.path == "/status":
                return super().do_GET()
            if manager_status and self.path == "/catalog" and self.authenticated():
                # External release discovery is not part of the isolated
                # browser test; the signed Cura inventory remains real.
                return self.respond(200, {"releases": [], "status": "empty"})
            return self.respond(404, {"error": "Not found."})

        def do_POST(self):
            if self.path == "/cura-profiles":
                return super().do_POST()
            return self.respond(404, {"error": "Not found."})

    worker_token, installer_token = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    digest = "sha256:" + "c" * 64
    with (patch.object(combined_service, "INSTALLER_UID", os.geteuid()),
          patch.object(worker, "ENGINE_STORE", store.parent),
          patch.object(worker, "WORKER_UID", os.geteuid()),
          patch.object(service, "CURA_PREVIEW_SANDBOXED", True),
          patch.object(engine_installer_service, "STORE", store.parent),
          patch.object(engine_installer_service, "TOKEN", installer_token),
          patch("core.tasks.warm_gcode_preview_task.delay"),
          loopback(ProfileOnlyHandler) as installer_origin,
          loopback(PreviewOnlyHandler) as worker_origin,
          patch.object(installer, "_connection", return_value=(installer_origin, installer_token)),
          patch.dict(os.environ, {
              "MAKERVAULT_SLICER_WORKER_URL": worker_origin,
              "MAKERVAULT_SLICER_WORKER_TOKEN": worker_token,
              "SLICER_WORKER_TOKEN": worker_token,
              "MAKERVAULT_SLICER_WORKER_IMAGE": digest,
              "MAKERVAULT_SLICER_ENGINE_IMAGE_DIGEST": digest,
              "MAKERVAULT_SLICER_INSTALLER_URL": installer_origin if manager_status else "",
              "MAKERVAULT_SLICER_ENGINES_JSON": "",
          })):
        yield receipt, plate, native_output
