"""Only checksum-bound installed Anycubic vendor assets may reach profile IPC."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from slicer_worker.anycubic_profile_service import read_installed_anycubic_catalogue
from slicer_worker.anycubic_profile_bundle import AnycubicBundleError


class AnycubicInstalledProfileIPCTests(TestCase):
    def prepare(self, base):
        store = Path(base)
        root = store / "versions/anycubicslicernext/2.0.0.7"
        machine = root / "resources/profiles/Anycubic/machine"
        machine.mkdir(parents=True)
        (root / "resources/build-version.txt").write_text("2.0.0.7")
        parent = {"name":"Anycubic Kobra X base", "printable_height":"260"}
        child = {"name":"Anycubic Kobra X 0.4 nozzle",
                 "inherits":"Anycubic Kobra X base", "post_process":[]}
        entries = []
        for obj in (parent, child):
            filename = obj["name"]+".json"
            (machine / filename).write_text(json.dumps(obj))
            entries.append({"name":obj["name"],"sub_path":"machine/"+filename})
        index = {"name":"Anycubic","machine_list":entries,
                 "process_list":[],"filament_list":[]}
        (root / "resources/profiles/Anycubic.json").write_text(json.dumps(index))
        binary = root / "bin/AnycubicSlicerNext"
        binary.parent.mkdir()
        binary.write_bytes(b"\x7fELFfixture")
        digest = hashlib.sha256(binary.read_bytes()).hexdigest()
        (root / "approved-identity.json").write_text(json.dumps({
            "engine":"anycubicslicernext", "version":"2.0.0.7",
            "binary":str(binary),"binary_sha256":digest,
        }))
        return store, digest

    def test_search_and_complete_parent_chain_are_exact_version_scoped(self):
        with TemporaryDirectory() as folder:
            store,digest = self.prepare(folder)
            with patch("slicer_worker.anycubic_profile_service._approved_versions",
                       return_value=[{"version":"2.0.0.7"}]):
                requested = {"engine":"anycubicslicernext", "version":"2.0.0.7",
                             "kind":"printer","action":"search","query":"Kobra X",
                             "offset":0}
                result = read_installed_anycubic_catalogue(store,requested)
                self.assertEqual(result["total_matches"],2)
                self.assertEqual(len(result["profiles"][0]["sha256"]),64)
                requested = {"engine":"anycubicslicernext","version":"2.0.0.7",
                             "kind":"printer","action":"chain",
                             "name":"Anycubic Kobra X 0.4 nozzle",
                             "sub_path":"machine/Anycubic Kobra X 0.4 nozzle.json"}
                chain = read_installed_anycubic_catalogue(store, requested)
                self.assertEqual([row["name"] for row in chain["profiles"]],
                                 ["Anycubic Kobra X base","Anycubic Kobra X 0.4 nozzle"])
                self.assertEqual(chain["import_status"],"candidate_only")
                with self.assertRaises(AnycubicBundleError):
                    read_installed_anycubic_catalogue(store,{**requested,"version":"2.0.0.6"})

    def test_never_admits_nonempty_vendor_script_or_unapproved_version(self):
        with TemporaryDirectory() as folder:
            store,digest = self.prepare(folder)
            request = {"engine":"anycubicslicernext","version":"2.0.0.7",
                       "kind":"printer","action":"chain",
                       "name":"Anycubic Kobra X 0.4 nozzle",
                       "sub_path":"machine/Anycubic Kobra X 0.4 nozzle.json"}
            # The fixture writes an approved identity; explicitly simulate an
            # unapproved inventory rather than relying on an implicit empty store.
            with patch("slicer_worker.anycubic_profile_service._approved_versions",
                       return_value=[]):
                with self.assertRaisesRegex(AnycubicBundleError, "not verified and installed"):
                    read_installed_anycubic_catalogue(store,request)
            # The real inventory recognises the fixture identity. Verify that
            # tampering with the executable still blocks access.
            binary = store / "versions/anycubicslicernext/2.0.0.7/bin/AnycubicSlicerNext"
            original = binary.read_bytes()
            binary.write_bytes(original + b"tampered")
            with self.assertRaisesRegex(AnycubicBundleError, "identity differs"):
                read_installed_anycubic_catalogue(store,request)
            binary.write_bytes(original)
            file=store/"versions/anycubicslicernext/2.0.0.7/resources/profiles/Anycubic/machine/Anycubic Kobra X 0.4 nozzle.json"
            obj=json.loads(file.read_text())
            obj["post_process"]=["echo command"]
            file.write_text(json.dumps(obj))
            with patch("slicer_worker.anycubic_profile_service._approved_versions",
                       return_value=[{"version":"2.0.0.7"}]):
                with self.assertRaisesRegex(AnycubicBundleError,"executable script"):
                    read_installed_anycubic_catalogue(store,request)
