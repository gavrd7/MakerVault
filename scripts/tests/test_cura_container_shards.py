"""Check the signed browser selection without building or running containers."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest


ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / "scripts/check_cura_container_staging.sh"


class CuraContainerShardsTests(unittest.TestCase):
    def invoke(self, *args):
        return subprocess.run(
            ["bash", str(HARNESS), *args], cwd=ROOT, check=False,
            capture_output=True, text=True, timeout=10,
        )

    def scenarios(self, *args):
        result = self.invoke("--list-browser-scenarios", *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.splitlines()

    def test_two_nonempty_shards_cover_the_full_in_order_browser_suite(self):
        all_cases = self.scenarios()
        first = self.scenarios("1")
        second = self.scenarios("2")
        self.assertEqual(self.scenarios("all"), all_cases)
        self.assertEqual(len(all_cases), len(set(all_cases)))
        self.assertTrue(first)
        self.assertTrue(second)
        self.assertEqual(first + second, all_cases)
        self.assertLessEqual(abs(len(first) - len(second)), 1)
        self.assertIn("desktop", all_cases)
        self.assertIn("mobile", all_cases)
        self.assertIn("desktop-solid-edits", all_cases)

    def test_dedicated_queue_suite_runs_once_across_ci_shards(self):
        # An empty store fails preflight before Docker; the schedule is
        # already computed just as it is for a real signed store.
        with TemporaryDirectory() as empty:
            for shard, expected in (("all", 1), ("1", 1), ("2", 0)):
                with self.subTest(shard=shard):
                    result = self.invoke(empty, shard)
                    self.assertEqual(result.returncode, 1, result.stderr)
                    self.assertIn(f"{expected} dedicated queue suites", result.stdout)
                    self.assertNotIn("docker", result.stderr.lower())

    def test_invalid_shard_is_rejected_before_any_container_work(self):
        for args in (("--list-browser-scenarios", "0"), ("unused-store", "3"),
                     ("--list-browser-scenarios", ""), ("--list-browser-scenarios", "1", "extra")):
            with self.subTest(args=args):
                result = self.invoke(*args)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertFalse(result.stdout)
