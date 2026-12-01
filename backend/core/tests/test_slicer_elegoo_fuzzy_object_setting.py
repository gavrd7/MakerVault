"""Document the official Elegoo object-setting research boundary."""
import io
import zipfile
from defusedxml import ElementTree as ET

from django.test import SimpleTestCase

from scripts.build_snapmaker_semantic_fixture import make
from scripts.probe_elegoo_fuzzy_object_setting import with_native_object_fuzzy_option
from slicer_worker.runner import WorkerError
from slicer_worker.three_mf_validation import validate_worker_3mf


class NativeElegooFuzzyObjectSettingResearchTests(SimpleTestCase):
    def test_original_painted_project_is_safe_but_override_needs_worker_review(self):
        original = make(
            "fuzzy", preserve_native_placement=True, full_facet=True)
        validate_worker_3mf(original)
        changed = with_native_object_fuzzy_option(original)
        self.assertNotEqual(original, changed)
        with zipfile.ZipFile(io.BytesIO(changed)) as bundle:
            root = ET.fromstring(bundle.read("Metadata/model_settings.config"))
        values = [
            row.attrib for row in root.findall("./object/metadata")
            if row.get("key") == "fuzzy_skin"]
        self.assertEqual(values, [{"key": "fuzzy_skin", "value": "none"}])
        # Deliberately keep research metadata out of the approved transport.
        with self.assertRaises(WorkerError):
            validate_worker_3mf(changed)
        validate_worker_3mf(
            changed, allow_elegoo_research_fuzzy_object=True)

    def test_external_fuzzy_option_is_only_allowed_in_isolated_research(self):
        source = make(
            "fuzzy", preserve_native_placement=True, full_facet=True)
        altered = with_native_object_fuzzy_option(
            source, native_mode="external")
        with self.assertRaises(WorkerError):
            validate_worker_3mf(altered)
        validate_worker_3mf(
            altered, allow_elegoo_research_fuzzy_object=True)
        with zipfile.ZipFile(io.BytesIO(altered)) as bundle:
            root = ET.fromstring(bundle.read("Metadata/model_settings.config"))
        self.assertEqual(
            [row.get("value") for row in root.findall("./object/metadata")
             if row.get("key") == "fuzzy_skin"],
            ["external"])
        with self.assertRaises(ValueError):
            with_native_object_fuzzy_option(source, native_mode="allwalls")

    def test_fuzzy_object_option_cannot_be_inserted_twice(self):
        source = make(
            "fuzzy", preserve_native_placement=True, full_facet=True)
        modified = with_native_object_fuzzy_option(source)
        with self.assertRaisesRegex(ValueError, "already configured"):
            with_native_object_fuzzy_option(modified)
