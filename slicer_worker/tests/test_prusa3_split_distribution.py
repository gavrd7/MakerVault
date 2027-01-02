from dataclasses import replace
import hashlib
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from slicer_worker import prusa3_split_distribution as split
from slicer_worker.engine_store_admin import _manifest, _write
from slicer_worker.engine_store_lifecycle import installed_versions, activate_installed
from slicer_worker.prusa3_candidate_identity import sha256_file
from slicer_worker.prusa3_worker_contract import REVIEWED


class SplitDistributionTests(unittest.TestCase):
    def test_exact_reassembly_and_atomic_rejection(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            ref=root/"reference"
            binary=ref/"app/bin/slic3r-app-launcher"
            loader=ref/split.LOADER
            vendor=ref/split.MATDB
            runtime=ref/"runtime/lib/ld-linux-x86-64.so.2"
            for path,data in ((binary,b"binary"),(loader,b"loader"),(vendor,b"material"),(runtime,b"loader")):
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_bytes(data)
                path.chmod(0o644 if path==vendor else 0o755)
            (ref/"app/resources/presets").mkdir()
            (ref/"app/resources/empty").touch()
            (ref/"app/bin/runtime-link").symlink_to("../../runtime/lib/ld-linux-x86-64.so.2")
            receipt=replace(REVIEWED,binary_sha256=sha256_file(binary)[0],loader_sha256=sha256_file(loader)[0])
            store=root/"store"
            old=store/"versions/prusaslicer/2.9.8/prusa-slicer"
            old.parent.mkdir(parents=True)
            old.write_bytes(b"stable")
            old.chmod(0o755)
            active={"schema_version":1,"engines":{"prusaslicer":{"version":"2.9.8","binary":str(old),"binary_sha256":sha256_file(old)[0]}}}
            _write(store,active)
            archive=root/"app.tar.gz"
            def runtime_fetch(scratch, stage):
                shutil.copytree(ref/"runtime",stage/"runtime",symlinks=True)
            def material_fetch(target):
                shutil.copyfile(vendor,target)
            with patch.object(split,"MATDB_SHA",sha256_file(vendor)[0]),patch.object(split,"MATDB_SIZE",vendor.stat().st_size):
                pin=split.pack_application(ref,archive,receipt)
                pin2=split.pack_application(ref,root/"app2.tar.gz",receipt)
                self.assertEqual(pin,pin2)
                def stage(**changes):
                    kwargs=dict(app_digest=pin["app_sha256"],app_size=pin["app_size"],
                                full_tree_digest=pin["tree_sha256"],qualify=lambda p:None,
                                runtime_fetch=runtime_fetch,material_fetch=material_fetch)
                    kwargs.update(changes)
                    return split.stage_split_prusa3(store,archive,receipt,**kwargs)
                def bad_runtime(scratch, stage):
                    runtime_fetch(scratch,stage)
                    (stage/"runtime/extra").touch()
                for changes in ({"app_digest":"a"*64},{"runtime_fetch":bad_runtime},
                                {"qualify":lambda p:(_ for _ in ()).throw(ValueError("native failure"))}):
                    with self.assertRaises(ValueError):stage(**changes)
                    self.assertEqual(_manifest(store),active)
                    self.assertEqual(list(old.parent.parent.iterdir()),[old.parent])
                dest=stage()
                self.assertEqual(_manifest(store),active)
                self.assertTrue((dest/"prusa3-split-source-receipt.json").is_file())
                self.assertEqual({r["version"]:r["active"] for r in installed_versions(store)["prusaslicer"]},
                                 {"2.9.8":True,receipt.version:False})
                activate_installed(store,"prusaslicer",receipt.version)
                self.assertEqual(activate_installed(store,"prusaslicer","2.9.8"),active)
