"""All engine distributions use the same no-surprise upgrade policy."""
import unittest

from slicer_worker.engine_update_policy import automatically_activate_installed_engine
from slicer_worker.engine_registry import SUPPORTED


class SharedEngineUpdatePolicyTests(unittest.TestCase):
    def test_initial_install_of_every_engine_auto_activates(self):
        for engine in SUPPORTED:
            with self.subTest(engine=engine):
                self.assertTrue(automatically_activate_installed_engine({}, engine))
                self.assertEqual(
                    automatically_activate_installed_engine(
                        {"orcaslicer": {"version": "2.5.3"}}, engine),
                    engine != "orcaslicer")

    def test_updates_never_silently_replace_existing_engine(self):
        for engine in SUPPORTED:
            with self.subTest(engine=engine):
                self.assertFalse(automatically_activate_installed_engine(
                    {engine: {"version": "older-qualified-version"}}, engine))

    def test_rejects_untrusted_active_inventory(self):
        for value in (None, [], "orcaslicer"):
            with self.assertRaises(ValueError):
                automatically_activate_installed_engine(value, "orcaslicer")
        for value in (None, "", 5):
            with self.assertRaises(ValueError):
                automatically_activate_installed_engine({}, value)


if __name__ == "__main__":
    unittest.main()


class ExperimentalActivationTests(unittest.TestCase):
    def test_beta_is_never_automatically_activated_even_first_install(self):
        self.assertFalse(automatically_activate_installed_engine({}, "bambustudio", prerelease=True))
