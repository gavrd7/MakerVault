"""Runtime lease behaviour on Linux, including inherited FD lifetime."""
import fcntl
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from slicer_worker import cura_runtime_lock as runtime
from slicer_worker.runner import WorkerError


class CuraRuntimeLeaseTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "cura-versions"
        self.version = "5.14.0"
        self.entry = self.root / self.version
        self.entry.mkdir(parents=True)

    def lease(self, *, exclusive=False):
        return runtime.cura_runtime_lease(self.root, self.version, exclusive=exclusive)

    def test_shared_reads_and_exclusive_removal_are_mutually_compatible_only_as_intended(self):
        with self.lease(), self.lease():
            with self.assertRaises(runtime.CuraRuntimeBusy), self.lease(exclusive=True):
                self.fail("removal entered while readers were using the runtime")
        with self.lease(exclusive=True):
            with self.assertRaises(runtime.CuraRuntimeBusy), self.lease():
                self.fail("reader entered while removal was active")
            self.entry.rename(self.root / ".removed")
        with self.assertRaisesRegex(WorkerError, "not available"), self.lease():
            self.fail("removed entry is not usable")

    def test_inherited_lease_protects_runtime_after_parent_closes(self):
        # An independent exec holds the same descriptor that CuraEngine
        # inherits. No signal or timeout is required to release the parent's copy.
        with self.lease() as fd:
            child = subprocess.Popen(
                [sys.executable, "-c", "import sys; sys.stdin.buffer.read()"],
                stdin=subprocess.PIPE, pass_fds=(fd,),
            )
        try:
            with self.assertRaises(runtime.CuraRuntimeBusy), self.lease(exclusive=True):
                self.fail("native child's lease no longer protects the directory")
        finally:
            child.communicate(timeout=5)
        with self.lease(exclusive=True):
            self.assertEqual(child.returncode, 0)

    def test_renamed_and_reinstalled_entry_is_not_the_opened_inode(self):
        flock = fcntl.flock

        def replace_then_lock(fd, flags):
            self.entry.rename(self.root / ".removed")
            self.entry.mkdir()
            return flock(fd, flags)

        with patch.object(runtime.fcntl, "flock", side_effect=replace_then_lock):
            with self.assertRaisesRegex(WorkerError, "changed during admission"), self.lease():
                self.fail("stale inode was accepted")
        with self.lease():
            self.assertTrue(self.entry.is_dir())

    def test_symlink_entry_is_refused(self):
        self.entry.rename(self.root / ".original")
        self.entry.symlink_to(".original")
        with self.assertRaises(WorkerError), self.lease():
            self.fail("accepted a symlinked runtime")
