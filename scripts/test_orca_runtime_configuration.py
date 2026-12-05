import tempfile
import unittest
from pathlib import Path
from orca_runtime_configuration import collect, ffmpeg_candidates, python_config


class ConfigurationTests(unittest.TestCase):
    def test_ffmpeg_candidates(self):
        result = ffmpeg_candidates([
            "libavcodec license: LGPL version 2.1 or later",
            "FFmpeg version n7.0.3",
            "--prefix=/build --enable-shared --disable-static",
            "libavutil license: GPL version 2 or later",
            "arbitrary unrelated --enable-gpl",
        ], "libavcodec")
        self.assertEqual(result["license_literals"], ["LGPL version 2.1 or later"])
        self.assertEqual(result["configure_candidates"],
                         ["--prefix=/build --enable-shared --disable-static"])
        self.assertEqual(result["version_literals"], ["n7.0.3"])
        self.assertEqual(result["status"], "candidate")

    def test_ambiguous_or_missing_evidence(self):
        self.assertEqual(ffmpeg_candidates([], "libavcodec")["status"], "review-required")
        self.assertEqual(ffmpeg_candidates([
            "libavcodec license: LGPL version 2.1 or later",
            "libavcodec license: GPL version 3 or later",
            "--prefix=/build --enable-shared",
        ], "libavcodec")["status"], "review-required")

    def test_python_literal_and_nonexecution(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "metadata.py"
            path.write_text("raise RuntimeError('must not execute')\n"
                            "build_time_vars = {'CONFIG_ARGS': '--enable-shared', 'OTHER': 1}")
            self.assertEqual(python_config(path), {"CONFIG_ARGS": "--enable-shared"})
            path.write_text("build_time_vars = dict(CONFIG_ARGS='bad')")
            with self.assertRaises(ValueError):
                python_config(path)

    def test_empty_payload_is_not_positive_evidence(self):
        with tempfile.TemporaryDirectory() as temp:
            result = collect(Path(temp))
            self.assertTrue(all(not entries for entries in result["ffmpeg"].values()))
            self.assertEqual(result["python"], [])

    def test_real_strings_probe_and_symlink_exclusion(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            runtime = root / "lib/orca-runtime"
            runtime.mkdir(parents=True)
            vendor = runtime / "libavcodec.so.61.3.100"
            vendor.write_bytes(b"\x7fELF\x00libavcodec license: LGPL version 2.1 or later\x00"
                               b"--prefix=/build --enable-shared\x00FFmpeg version n7.0.3\x00")
            (runtime / "libavcodec.so.61").symlink_to(vendor.name)
            entries = collect(root)["ffmpeg"]["libavcodec"]
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0]["status"], "candidate")
            self.assertEqual(len(entries[0]["sha256"]), 64)


if __name__ == "__main__":
    unittest.main()
