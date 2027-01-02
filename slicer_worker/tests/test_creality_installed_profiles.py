import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from slicer_worker import creality_installed_profiles as service


class CrealityInstalledProfilesTests(unittest.TestCase):
    def test_receipt_and_preset_membership(self):
        with TemporaryDirectory() as directory:
            store = Path(directory)
            root = store / "versions/crealityprint/8.0.0"
            runtime = root / "squashfs-root"
            profiles = runtime / "resources/profiles"
            (profiles / "Creality/machine").mkdir(parents=True)
            (runtime / "bin").mkdir()
            (runtime / "AppRun").write_bytes(b"launcher")
            (runtime / "bin/CrealityPrint").write_bytes(b"native")
            preset = profiles / "Creality/machine/K2.json"
            preset.write_text('{"type":"machine"}')
            manifest = {"machine_list":[{"name":"K2","sub_path":"machine/K2.json"}], "process_list":[], "filament_list":[]}
            index = profiles / "Creality.json"
            index.write_text(json.dumps(manifest))
            digest = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
            launcher = digest(runtime / "AppRun")
            with patch.multiple(service, LAUNCHER=launcher, NATIVE=digest(runtime / "bin/CrealityPrint"), INDEX=digest(index)), patch.object(service, "_approved_versions", return_value=[{"version":"8.0.0","binary_sha256":launcher}]):
                service.publish_profile_receipt(root, {"bundle_sha256": service.ARCHIVE})
                header = {"engine": "crealityprint", "version":"8.0.0"}
                self.assertEqual(service.read_installed_creality_catalogue(store,{**header,"action":"vendors"})["vendors"], ["Creality"])
                request = {**header,"action":"preset","vendor":"Creality","kind":"printer","name":"K2","sub_path":"machine/K2.json"}
                self.assertIn("base64",service.read_installed_creality_catalogue(store,request))
                for bad in ({"sub_path":"../K2.json"}, {"name":"wrong"}, {"version":"7.3.3"}, {"vendor":"../../"}):
                    with self.assertRaises(ValueError):
                        service.read_installed_creality_catalogue(store,{**request,**bad})
                preset.write_text('{"type":"machine","changed":true}')
                with self.assertRaisesRegex(ValueError, "changed"):
                    service.read_installed_creality_catalogue(store,request)
