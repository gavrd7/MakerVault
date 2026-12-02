"""Anycubic official inert script declarations never become runnable commands."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from slicer_worker.orca_runner import _native_json
from slicer_worker.runner import WorkerError


class AnycubicNativeScriptContractTests(TestCase):
    def test_anycubic_inert_fields_removed_from_worker_copy(self):
        with TemporaryDirectory() as directory:
            file = Path(directory) / "printer.json"
            file.write_text(json.dumps({
                "name": "Anycubic Kobra X 0.4 nozzle",
                "post_process": [],
                "post_process_scripts": "",
                "post_processing": None,
                "print_host": "https://printer.example.invalid",
            }))
            _native_json(file, native_family="anycubic")
            data = json.loads(file.read_text())
            self.assertEqual(set(data), {"name"})

    def test_nonempty_script_fails_for_every_native_family(self):
        for payload in (
            {"post_process": ["/usr/bin/sh -c malicious"]},
            {"post_processing": "echo test"},
            {"post_process_scripts": ["echo test"]},
            {"post_processing_scripts": [""]},
        ):
            with self.subTest(payload=payload), TemporaryDirectory() as directory:
                file = Path(directory) / "printer.json"
                file.write_text(json.dumps(payload))
                for family in ("anycubic", "orca"):
                    with self.assertRaises(WorkerError):
                        _native_json(file, native_family=family)

    def test_orca_still_rejects_even_inert_post_process(self):
        with TemporaryDirectory() as directory:
            file = Path(directory) / "printer.json"
            file.write_text('{"post_process":[]}')
            with self.assertRaises(WorkerError):
                _native_json(file)
