"""Bambu worker shares standard engine selection and checksum admission."""
import base64
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import uuid

from slicer_worker.runner import WorkerError
from slicer_worker.service import _decode_payload
from slicer_worker.engine_registry import (
    configured_engines, BAMBU_VERSION, BAMBU_RUNTIME_SHA256,
)


class BambuWorkerAdmissionTests(TestCase):
    def payload(self):
        encoded=lambda raw:base64.b64encode(raw).decode()
        return {
            "job_id": str(uuid.uuid4()), "engine": "bambustudio",
            "engine_version": BAMBU_VERSION,
            "model": encoded(b"fixture STL"),
            "printer_profile": encoded(b'{"type":"machine","name":"X1C"}'),
            "process_profile": encoded(b'{"type":"process","name":"Standard"}'),
            "filament_profile": encoded(b'{"type":"filament","name":"PLA"}'),
        }

    def test_bambu_payload_requires_only_normal_worker_contract(self):
        with patch.dict(os.environ, {}, clear=True):
            decoded = _decode_payload(self.payload())
            self.assertEqual(decoded["model"], b"fixture STL")
            self.assertEqual(decoded["model_format"], "stl")
            bad = self.payload()
            bad["filament_profiles"] = [bad["filament_profile"]] * 2
            with self.assertRaisesRegex(WorkerError, "Multi-filament"):
                _decode_payload(bad)

    def test_exact_pinned_runtime_required_in_static_registry(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/"bambu-run"
            path.write_bytes(b"fixture only")
            path.chmod(0o555)
            entry={"binary":str(path),"version":BAMBU_VERSION,
                   "binary_sha256":BAMBU_RUNTIME_SHA256}
            env={
                "SLICER_WORKER_ENABLED":"1",
                "SLICER_WORKER_TOKEN":"x"*48,
                "SLICER_ENGINES_JSON":json.dumps({"bambustudio":entry}),
            }
            with patch("slicer_worker.engine_registry._read_active_manifest", return_value=None),\
                 patch("slicer_worker.engine_registry._hash_binary", return_value=BAMBU_RUNTIME_SHA256),\
                 patch.dict(os.environ,env,clear=True):
                self.assertEqual(configured_engines()["bambustudio"]["version"],BAMBU_VERSION)
                entry["binary_sha256"] = "0"*64
                os.environ["SLICER_ENGINES_JSON"]=json.dumps({"bambustudio":entry})
                self.assertEqual(configured_engines(), {})
                entry["binary_sha256"]=BAMBU_RUNTIME_SHA256
                entry["version"]="02.10.00.00"
                os.environ["SLICER_ENGINES_JSON"]=json.dumps({"bambustudio":entry})
                self.assertEqual(configured_engines(), {})


    def test_dynamic_bambu_runtime_requires_verified_installer_owned_manifest(self):
        from slicer_worker import engine_registry
        with TemporaryDirectory() as tmp:
            store=Path(tmp)
            root=store/"versions"/"bambustudio"/"02.10.00.00"/"squashfs-root"
            root.mkdir(parents=True)
            binary=root/"AppRun"
            binary.write_bytes(b"verified installed Bambu native executable")
            binary.chmod(0o555)
            digest=hashlib.sha256(binary.read_bytes()).hexdigest()
            record={"binary":str(binary),"version":"02.10.00.00",
                    "binary_sha256":digest}
            manifest=store/"active.json"
            manifest.write_text(json.dumps({"schema_version":1,"engines":{"bambustudio":record}}))
            with patch.object(engine_registry,"ENGINE_STORE",store), \
                 patch.object(engine_registry,"ACTIVE_MANIFEST",manifest), \
                 patch.dict(os.environ,{"SLICER_WORKER_TOKEN":"x"*48},clear=True):
                self.assertEqual(configured_engines()["bambustudio"]["version"],"02.10.00.00")
                manifest.write_text(json.dumps({"schema_version":1,"engines":{
                    "bambustudio":{**record,"binary_sha256":"0"*64}}}))
                self.assertEqual(configured_engines(),{})
