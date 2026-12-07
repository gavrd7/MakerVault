"""Verify the release always publishes a paired, digest-pinned slicer image.

This is a static contract test; it does not push GHCR images.
"""
from pathlib import Path
import json
import re
import unittest

ROOT = Path(__file__).resolve().parents[2]


class ReleaseImageContractTests(unittest.TestCase):
    def test_one_tag_workflow_publishes_slicer_then_main(self):
        workflow = (ROOT / ".github/workflows/publish-container.yml").read_text()
        self.assertIn('tags:\n      - "v*"', workflow)
        self.assertIn("slicer_worker/Dockerfile.generic", workflow)
        self.assertIn("ghcr.io/gavrd7/makervault-slicer:", workflow)
        self.assertIn("ghcr.io/gavrd7/makervault-slicer:latest", workflow)
        self.assertIn("!contains(steps.version.outputs.version, '-')", workflow)
        self.assertIn("id: slicer", workflow)
        self.assertLess(
            workflow.index("name: Publish version-matched combined slicer image"),
            workflow.index("name: Build and publish multi-platform image"),
        )
        self.assertIn("MAKERVAULT_SLICER_ENGINE_IMAGE_DIGEST=${{ steps.slicer.outputs.digest }}", workflow)
        self.assertIn("MAKERVAULT_SLICER_WORKER_IMAGE=${{", workflow)
        self.assertIn("name: Verify released application embeds the matching slicer digest", workflow)
        self.assertFalse((ROOT / ".github/workflows/publish-combined-slicer.yml").exists())

    def test_compose_uses_stable_slicer_service_and_preserves_legacy_dns(self):
        compose = (ROOT / "docker-compose.yml").read_text()
        self.assertIn("  makervault-slicer:\n", compose)
        self.assertNotIn("  slicer-worker:\n", compose)
        self.assertEqual(compose.count("    container_name: makervault-slicer"), 1)
        self.assertIn(
            "MAKERVAULT_SLICER_WORKER_URL: http://makervault-slicer:8088",
            compose,
        )
        self.assertIn(
            "MAKERVAULT_SLICER_INSTALLER_URL: http://makervault-slicer:8091",
            compose,
        )
        service = compose.split("\n  makervault-slicer:\n", 1)[1].split(
            "\nnetworks:\n", 1
        )[0]
        self.assertIn("      makervault:\n        aliases:\n", service)
        self.assertIn("          - slicer-worker\n", service)
        self.assertIn(
            "SLICER_ENGINE_STORAGE:-makervault_slicer_engines", service
        )
        self.assertIn("slicer_worker.combined_service", service)
        self.assertIn("ghcr.io/gavrd7/makervault-slicer:latest", service)

    def test_backend_frontend_and_release_guidance_versions_match(self):
        backend = (ROOT / "backend/makervault/version.py").read_text()
        match = re.search(r'^VERSION = "([0-9]+\.[0-9]+\.[0-9]+)"$', backend, re.M)
        self.assertIsNotNone(match)
        version = match.group(1)
        frontend = json.loads((ROOT / "frontend/package.json").read_text())
        self.assertEqual(version, frontend["version"])
        # The README is a project homepage, not a release manifest.
        # Keep its release-history link intact and check the current version
        # against the first release heading in the authoritative changelog.
        self.assertIn("CHANGELOG.md", (ROOT / "README.md").read_text())
        changelog = (ROOT / "CHANGELOG.md").read_text()
        release = re.search(r"^## v([0-9]+\.[0-9]+\.[0-9]+)(?:\s|$)", changelog, re.M)
        self.assertIsNotNone(release)
        self.assertEqual(version, release.group(1))
        self.assertIn(f"MakerVault v{version}", (ROOT / ".env.example").read_text())
        workflow = (ROOT / ".github/workflows/publish-container.yml").read_text()
        self.assertIn('frontend/package.json', workflow)
        self.assertIn('FRONTEND_VERSION', workflow)
        self.assertIn('Validate release tag against application version', workflow)

    def test_published_app_defaults_to_release_pinned_slicer_identity(self):
        dockerfile = (ROOT / "Dockerfile").read_text()
        compose = (ROOT / "docker-compose.yml").read_text()
        self.assertIn("ARG MAKERVAULT_SLICER_ENGINE_IMAGE_DIGEST", dockerfile)
        self.assertIn("ARG MAKERVAULT_SLICER_WORKER_IMAGE", dockerfile)
        self.assertIn("ENV MAKERVAULT_SLICER_WORKER_IMAGE=", dockerfile)
        self.assertIn("MAKERVAULT_SLICER_ENGINE_IMAGE_DIGEST=", dockerfile)
        self.assertIn("ghcr.io/gavrd7/makervault-slicer:latest", compose)
        self.assertNotIn("ghcr.io/gavrd7/makervault-slicer:1.7.0", compose)
        self.assertNotIn("      MAKERVAULT_SLICER_ENGINE_IMAGE_DIGEST:", compose)
        self.assertNotIn("      MAKERVAULT_SLICER_WORKER_IMAGE:", compose)
        self.assertIn("slicer_worker.combined_service", compose)


if __name__ == "__main__":
    unittest.main()
