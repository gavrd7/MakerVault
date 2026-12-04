"""Match official Anycubic Xvfb acceptance and production runner environment."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from slicer_worker.anycubic_display_runtime import (
    anycubic_display_command, anycubic_display_environment,
)


class AnycubicIsolatedDisplayTests(TestCase):
    def test_reuses_fixed_virtual_display_for_official_installer_and_worker(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            command = anycubic_display_command(
                ["/opt/engine-store/versions/anycubicslicernext/2.0.0.7/runtime/AppRun",
                 "--help"], workdir=root)
            self.assertEqual(command[:4], [
                "/usr/bin/xvfb-run", "-a", "-s", "-screen 0 1024x768x24"])
            self.assertTrue(command[4].endswith("/runtime/AppRun"))
            env = anycubic_display_environment({
                "HOME": tmp, "PATH": "/usr/bin:/bin",
                "DISPLAY": ":0", "XAUTHORITY": "/home/user/.Xauthority",
                "QT_QPA_PLATFORM": "offscreen"})
            self.assertEqual(env["HOME"], tmp)
            self.assertNotIn("DISPLAY", env)
            self.assertNotIn("XAUTHORITY", env)
            self.assertEqual(env["QT_QPA_PLATFORM"], "xcb")
            self.assertEqual(env["GDK_BACKEND"], "x11")
            self.assertEqual(env["WEBKIT_DISABLE_DMABUF_RENDERER"], "1")

    def test_rejects_relative_or_symlinked_workdirs_and_injected_arguments(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            linked = root / "linked"
            linked.symlink_to(root, target_is_directory=True)
            for path, argv in (
                (Path("relative"), ["runtime"]),
                (linked, ["runtime"]),
                (root, []),
                (root, ["runtime", "arg\x00injection"]),
                (root, ["runtime", None]),
            ):
                with self.subTest(path=path, argv=argv), self.assertRaises(ValueError):
                    anycubic_display_command(argv, workdir=path)
            with self.assertRaises(ValueError):
                anycubic_display_environment(None)
