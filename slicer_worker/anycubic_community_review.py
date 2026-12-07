"""Deliberately reviewed offline native receipts for exact community payloads.

These results were audited from the actual source-bound native G-code suite,
not inferred from a successful installation, application version or GitHub
release name. Future archives and other packagers require separate review.

Evidence: MakerVault Actions run 47693404721, artifact 16006207274,
anycubic-community-native-review.json SHA-256:
655e1cf8b0829566a88590fa1d6c51988d64007acb6ccdc152107bf10c6316de
No physical ACE validation or printer submission is granted.
"""
from .anycubic_community_policy import (
    REVIEWED_ARCHIVES, REVIEWED_NATIVE_ELF, verify_community_release,
)
from .native_suite_evidence import native_suite_receipt

# Keep the checked-in reviewed evidence explicit, not dynamically downloaded
# from an Actions artifact or inferred from the current GitHub release.
REVIEWED_SUITE_207 = {
    "anycubic-kobra-x-worker-stl": True,
    "anycubic-kobra-x-3mf": True,
    "anycubic-expanded-materials-5-8": True,
    "anycubic-expanded-materials-9-16": True,
    "anycubic-colour-facets": True,
    "anycubic-seam-placement": True,
    "anycubic-support-masks": True,
    "anycubic-two-model-support-masks": True,
    "anycubic-fuzzy-placement": True,
    "anycubic-variable-layer-z": True,
    "anycubic-positive-modifier-infill": True,
    "anycubic-painted-negative-cutout": True,
    "anycubic-combined-spatial-effects": False,
    # All ten one-model colour/semantic/variable-layer fixture legs passed
    # independently of the known multi-object prime tower incompatibility.
    "anycubic-semantic-paint-combinations": True,
    "anycubic-two-model-painted-seam-fuzzy": True,
    "anycubic-two-model-matching-layer-tower": True,
    "anycubic-two-model-opposing-layers-no-tower": True,
    "anycubic-prime-tower-position": True,
    "anycubic-directional-flush": False,
    "anycubic-native-tower-flush": True,
}
REVIEWED_207 = {
    "provider": "MineTech13/anycubic-slicer-next",
    "version": "2.0.0.7",
    "archive_sha256": "df56cbca6ff6a2b7c148b03e717e345ec2744285e4b841d7afc83ce8344ab5bf",
    "native_elf_sha256": "18562b63fa9da65d6b8f7dfb7292a2bb5e4fb93a7e704702b93298b957714df4",
    "raw_payload_manifest_sha256": "78dc51e15115b1fefc90dfdf72170f792ff19a1b772612be2d2f3a9c840c3272",
    "launcher_sha256": "bb4d08fe01fb2e9c1f8a8d38b60c15c4502b3f7d0ccb6a449edddc7dfc809e08",
}


def reviewed_community_offline_receipt(release, candidate, *, installed_launcher_sha256):
    """Return only audited software feature evidence for the exact payload.

    A different or unqualified *valid* distribution gets a startup-only
    receipt via the caller. An artifact masquerading as the audited release
    but with altered source, native bytes or launcher is rejected entirely.
    """
    if not verify_community_release(release) or not isinstance(candidate, dict):
        raise ValueError("Unrecognized community native qualification identity.")
    provider, version = release["provider"], release["version"]
    if (provider, version) != (REVIEWED_207["provider"], REVIEWED_207["version"]):
        return None
    if (release["bundle_sha256"] != REVIEWED_207["archive_sha256"]
            or candidate.get("archive_sha256") != REVIEWED_207["archive_sha256"]
            or candidate.get("application_version") != version
            or candidate.get("native_elf_sha256") != REVIEWED_207["native_elf_sha256"]
            or candidate.get("payload_manifest_sha256")
                != REVIEWED_207["raw_payload_manifest_sha256"]
            or candidate.get("launcher_sha256") != REVIEWED_207["launcher_sha256"]
            or installed_launcher_sha256 != REVIEWED_207["launcher_sha256"]
            or candidate.get("runtime_approved") is not False
            or candidate.get("publisher_signature_verified") is not False
            or REVIEWED_ARCHIVES[(provider, version)][0]
                != REVIEWED_207["archive_sha256"]
            or REVIEWED_NATIVE_ELF[(provider, version)]
                != REVIEWED_207["native_elf_sha256"]):
        raise ValueError("Community native payload no longer matches its reviewed feature evidence.")
    receipt = native_suite_receipt("anycubicslicernext", version,
                                  installed_launcher_sha256, REVIEWED_SUITE_207)
    features = receipt["features"]
    if (features["printer_submission"] != "not_tested"
            or features["combined_features"] != "failed"
            or features["semantic_paint_combinations"] != "passed"
            or features["two_model_painted_semantics"] != "passed"
            or features["two_model_painted_shared_layers"] != "passed"
            or features["two_model_painted_independent_layers"] != "passed"
            or features["flush_volume_effect"] != "failed"
            or features["tower_flush_volume_effect"] != "passed"):
        raise ValueError("Anycubic offline review has unexpected feature scope.")
    return receipt
