"""Versioned, fixed-digest community release review for Anycubic Next.

GitHub's asset digest is only discovery metadata. A reviewed candidate must
match an independently inspected exact archive digest recorded here. This
policy never turns static checks or a successful --help into G-code approval.
"""
from .anycubic_community_distribution import PROVIDERS, VERSION

# Reviewed GitHub artifacts. Changes to upstream releases require a code review
# and new exact-native CI; never accept new mutable 'latest' assets silently.
REVIEWED_ARCHIVES = {
    ("MineTech13/anycubic-slicer-next", "2.0.0.7"):
        ("df56cbca6ff6a2b7c148b03e717e345ec2744285e4b841d7afc83ce8344ab5bf", 144144888),
    ("MineTech13/anycubic-slicer-next", "2.0.0.5"):
        ("9a88a16ec669d034571bc74f972f70fee17e87fe425d4ef1b3694409dcdc4b0d", 143960568),
    ("develonrails/anycubic-slicer-next", "2.0.0.5"):
        ("1af861100345135f221953847d90bddc37f1f43538f053fedbffd2744c394999", 144005624),
}


# Independently extracted native ELF SHA-256 from the approved immutable
# AppImage archives; version 2.0.0.5 was cross-checked across both providers.
REVIEWED_NATIVE_ELF = {
    ("MineTech13/anycubic-slicer-next", "2.0.0.7"):
        "18562b63fa9da65d6b8f7dfb7292a2bb5e4fb93a7e704702b93298b957714df4",
    ("MineTech13/anycubic-slicer-next", "2.0.0.5"):
        "1aaed17d8b37bec26a3396f2a6105ec7bda154bc2b2208a8bb74ed4bb32983e8",
    ("develonrails/anycubic-slicer-next", "2.0.0.5"):
        "1aaed17d8b37bec26a3396f2a6105ec7bda154bc2b2208a8bb74ed4bb32983e8",
}

def eligible_community_candidates(discovered):
    """Never offer an unreviewed GitHub asset for installation."""
    if not isinstance(discovered, list):
        return []
    rows = []
    for row in discovered:
        if not isinstance(row, dict):
            continue
        key = (row.get("provider"), row.get("version"))
        expected = REVIEWED_ARCHIVES.get(key)
        if not expected or row.get("source") != "community-anycubic-appimage":
            continue
        sha, size = expected
        if (row.get("bundle_sha256") != sha or row.get("asset_size") != size
                or row.get("architecture") != "linux/amd64"
                or row.get("engine") != "anycubicslicernext"
                or row.get("runtime_approved") is not False):
            continue
        # Preserving the discovery-time explicit origin makes it visible to
        # the UI, but a release catalogue entry does not approve native use.
        rows.append({**row, "notes": "Community AppImage; exact archive reviewed; native features require qualification",
                     "binary_sha256": sha, "distribution_reviewed": True})
    return rows


def verify_community_release(release):
    """Revalidate complete source selection at the installer boundary."""
    if not isinstance(release, dict) or release.get("distribution_reviewed") is not True:
        return False
    from .anycubic_community_distribution import community_candidates
    provider = release.get("provider")
    version = release.get("version")
    if provider not in PROVIDERS or not isinstance(version, str) or not VERSION.fullmatch(version):
        return False
    sha, size = REVIEWED_ARCHIVES.get((provider, version), (None, None))
    tag = ("v" if provider.startswith("MineTech13/") else "") + version
    url = f"https://github.com/{provider}/releases/download/{tag}/AnycubicSlicer-{version}-x86_64.AppImage"
    return (release.get("source") == "community-anycubic-appimage"
            and release.get("engine") == "anycubicslicernext"
            and release.get("architecture") == "linux/amd64"
            and release.get("bundle_sha256") == sha
            and type(release.get("asset_size")) is int
            and release["asset_size"] == size
            and release.get("bundle_url") == url)
