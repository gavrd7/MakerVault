#!/usr/bin/env python3
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from orca_static_symbol_evidence import classify, inspect


class StaticSymbolTests(unittest.TestCase):
    def test_definition_not_import(self):
        report = classify(["00000001 T boost::filesystem::path::clear()",
                           "                 U SSL_connect",
                           "00000002 t SSL_read",
                           "00000003 T ordinary_function"])
        self.assertEqual(report["defined_symbols_examined"], 3)
        self.assertEqual(report["groups"]["Boost"]["matching_definitions"], 1)
        self.assertEqual(report["groups"]["OpenSSL"]["matching_definitions"], 1)
        self.assertEqual(report["groups"]["Expat"]["matching_definitions"], 0)

    def test_counts_examples_and_empty(self):
        lines = [f"{i:08x} T png_read_{i}" for i in range(10)]
        report = classify(lines)["groups"]["PNG"]
        self.assertEqual(report["matching_definitions"], 10)
        self.assertEqual(len(report["examples"]), 5)
        self.assertEqual(classify([])["defined_symbols_examined"], 0)

    @unittest.skipUnless(all(shutil.which(x) for x in ("cc", "nm", "readelf", "strip")), "ELF tools required")
    def test_real_stripped_elf(self):
        with TemporaryDirectory() as temp:
            path = Path(temp)
            source = path / "fixture.c"
            source.write_text("int SSL_read(void) { return 1; } int main(void) { return SSL_read(); }\n")
            binary = path / "fixture"
            subprocess.run(["cc", "-o", str(binary), str(source)], check=True)
            before = inspect(binary)
            self.assertTrue(before["tables"]["regular"]["table_present"])
            self.assertEqual(before["tables"]["regular"]["groups"]["OpenSSL"]["matching_definitions"], 1)
            subprocess.run(["strip", "--strip-all", str(binary)], check=True)
            after = inspect(binary)
            self.assertFalse(after["tables"]["regular"]["table_present"])
            self.assertNotEqual(before["sha256"], after["sha256"])


if __name__ == "__main__":
    unittest.main()
