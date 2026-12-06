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
        machine = root / "runtime/resources/profiles/Anycubic/machine"
        machine.mkdir(parents=True)
        (root / "runtime/resources/build-version.txt").write_text("2.0.0.7")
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
        (root / "runtime/resources/profiles/Anycubic.json").write_text(json.dumps(index))
        binary = root / "runtime/bin/AnycubicSlicerNext"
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
            binary = store / "versions/anycubicslicernext/2.0.0.7/runtime/bin/AnycubicSlicerNext"
            original = binary.read_bytes()
            binary.write_bytes(original + b"tampered")
            with self.assertRaisesRegex(AnycubicBundleError, "identity differs"):
                read_installed_anycubic_catalogue(store,request)
            binary.write_bytes(original)
            file=store/"versions/anycubicslicernext/2.0.0.7/runtime/resources/profiles/Anycubic/machine/Anycubic Kobra X 0.4 nozzle.json"
            obj=json.loads(file.read_text())
            obj["post_process"]=["echo command"]
            file.write_text(json.dumps(obj))
            with patch("slicer_worker.anycubic_profile_service._approved_versions",
                       return_value=[{"version":"2.0.0.7"}]):
                with self.assertRaisesRegex(AnycubicBundleError,"executable script"):
                    read_installed_anycubic_catalogue(store,request)

    def test_artwork_resolves_model_manifest_and_rejects_wrong_hash(self):
        import base64
        with TemporaryDirectory() as folder:
            store, _ = self.prepare(folder)
            root = store / "versions/anycubicslicernext/2.0.0.7/runtime/resources/profiles"
            machine = root / "Anycubic/machine"
            child = machine / "Anycubic Kobra X 0.4 nozzle.json"
            data = json.loads(child.read_text())
            data["printer_model"] = "Anycubic Kobra X"
            child.write_text(json.dumps(data))
            index_path = root / "Anycubic.json"
            index = json.loads(index_path.read_text())
            index["machine_model_list"] = [{"name":"Anycubic Kobra X", "sub_path":"machine/model.json"}]
            index_path.write_text(json.dumps(index))
            (machine / "model.json").write_text(json.dumps({"type":"machine_model","name":"Anycubic Kobra X","bed_texture":"bed.svg"}))
            raw = b'<svg xmlns="http://www.w3.org/2000/svg"/>'
            (root / "Anycubic/bed.svg").write_bytes(raw)
            parent = machine / "Anycubic Kobra X base.json"
            resolved = json.loads(parent.read_text())
            resolved.update(data)
            resolved.pop("inherits", None)
            resolved_hash = hashlib.sha256(json.dumps(resolved, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
            request = {"engine":"anycubicslicernext","version":"2.0.0.7","kind":"printer","action":"artwork",
                       "asset_kind":"texture","name":data["name"],"sub_path":"machine/"+child.name,
                       "sha256":hashlib.sha256(child.read_bytes()).hexdigest(), "resolved_sha256":resolved_hash}
            with patch("slicer_worker.anycubic_profile_service._approved_versions", return_value=[{"version":"2.0.0.7"}]):
                result = read_installed_anycubic_catalogue(store, request)
                self.assertEqual(base64.b64decode(result["base64"]), raw)
                with self.assertRaises(AnycubicBundleError):
                    read_installed_anycubic_catalogue(store, {**request,"sha256":"0"*64})
                self.assertEqual(result["resolved_sha256"], resolved_hash)
                original_parent = parent.read_bytes()
                changed = json.loads(original_parent)
                changed["bed_texture"] = "different.svg"
                parent.write_text(json.dumps(changed))
                with self.assertRaisesRegex(AnycubicBundleError, "inherited profile identity"):
                    read_installed_anycubic_catalogue(store, request)
                parent.write_bytes(original_parent)
                (machine / "model.json").write_text(json.dumps({"type":"machine_model","name":"Anycubic Kobra X","bed_texture":"../bed.svg"}))
                with self.assertRaises(AnycubicBundleError):
                    read_installed_anycubic_catalogue(store, request)

    def test_cross_vendor_discovery_and_artwork_stay_in_exact_manifest(self):
        import base64
        with TemporaryDirectory() as folder:
            store, _ = self.prepare(folder)
            root = store / "versions/anycubicslicernext/2.0.0.7/runtime/resources/profiles"
            vendor = root / "Creality"
            machine = vendor / "machine"
            machine.mkdir(parents=True)
            data = {"name":"Creality K1 0.4 nozzle", "printer_model":"Creality K1"}
            raw = json.dumps(data).encode()
            (machine / "K1.json").write_bytes(raw)
            (machine / "K1+ (2026).json").write_text(json.dumps({"name":"Creality K1","type":"machine_model","bed_texture":"K1.svg"}))
            (vendor / "K1.svg").write_bytes(b"official artwork")
            (root / "Creality.json").write_text(json.dumps({"name":"Creality",
                "machine_list":[{"name":data["name"],"sub_path":"machine/K1.json"}],
                "machine_model_list":[{"name":"Creality K1","sub_path":"machine/K1+ (2026).json"}]}))
            (root / "Alias").symlink_to(vendor, target_is_directory=True)
            (root / "Alias.json").write_text((root / "Creality.json").read_text())
            base = {"engine":"anycubicslicernext","version":"2.0.0.7","kind":"printer"}
            with patch("slicer_worker.anycubic_profile_service._approved_versions", return_value=[{"version":"2.0.0.7"}]):
                self.assertEqual(read_installed_anycubic_catalogue(store,{**base,"action":"vendors"})["vendors"], ["Anycubic","Creality"])
                result = read_installed_anycubic_catalogue(store,{**base,"action":"search","vendor":"Creality"})
                self.assertEqual(result["total_matches"],1)
                request = {**base,"action":"artwork","asset_kind":"texture","vendor":"Creality",
                           "name":data["name"],"sub_path":"machine/K1.json","sha256":hashlib.sha256(raw).hexdigest(),
                           "resolved_sha256":hashlib.sha256(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()}
                self.assertEqual(base64.b64decode(read_installed_anycubic_catalogue(store,request)["base64"]), b"official artwork")
                for bad in ("Anycubic","Alias","../Creality"):
                    with self.assertRaises(AnycubicBundleError):
                        read_installed_anycubic_catalogue(store,{**request,"vendor":bad})
