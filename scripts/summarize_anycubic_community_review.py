#!/usr/bin/env python3
"""Emit a small, unambiguous Anycubic source-specific CI merge evidence matrix."""
import json
import os
from pathlib import Path

def main():
    root = Path.cwd()
    source = json.loads((root / "anycubic-community-native-review.json").read_text())
    installed = json.loads((root / "anycubic-community-install-lifecycle.json").read_text())
    artwork = json.loads((root / "anycubic-community-artwork-review.json").read_text())
    if (source.get("community_provider") != installed.get("source")
            or source.get("community_archive_sha256") != installed.get("archive_sha256")
            or source.get("qualification", {}).get("binary_sha256")
                != installed.get("installed_launcher_sha256")
            or source.get("installation_approved") is not False
            or installed.get("printer_submission_approved") is not False):
        raise ValueError("CI comparison spans mismatched Anycubic identities.")
    features = source["qualification"]["features"]
    if features.get("printer_submission") == "passed":
        raise ValueError("Offline software evidence cannot grant printer submission.")
    lines = [
        "## Anycubic Next — exact community ELF (offline only)",
        f"- Distribution: \`{source['community_provider']}\`",
        f"- Version: \`{source['qualification']['version']}\`",
        f"- Archive SHA-256: \`{source['community_archive_sha256']}\`",
        "- Actual production installer, native printer model catalogue and "
        "uninstall: **PASS** in a disposable engine-store",
        f"- Installed native vendors/models: "
        f"{installed['installed_native_profile_vendors']}/"
        f"{installed['installed_native_printer_models']}",
        f"- Native bed textures/STL models inspected: "
        f"{artwork['texture_count']}/{artwork['geometry_count']}",
        "- Publisher authentication: **NOT CLAIMED**; physical ACE routing: **NOT TESTED**",
        "",
        "| Native feature evidence | Result |",
        "|---|---|",
    ]
    for feature, state in sorted(features.items()):
        lines.append(f"| \`{feature}\` | {state} |")
    lines.extend(["", "A green diagnostic is **not** an unrestricted source/feature approval.",
                  "The installed store has no physical printer submission permission.",
                  "Unreviewed combinations and future releases remain fail-closed."])
    rendered = "\n".join(lines) + "\n"
    print(rendered)
    target = os.environ.get("GITHUB_STEP_SUMMARY")
    if target:
        with open(target, "a", encoding="utf-8") as output:
            output.write(rendered)

if __name__ == "__main__":
    main()
