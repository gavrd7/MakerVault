"""Review-only inventory of redistributed license and build manifest evidence.

Do not infer license compliance from presence of notices. The verified compact
stage already has root-contained links. This inventories exact bytes and copies
bounded top-level Flatpak build manifests for corresponding-source review.
"""
import hashlib
import json
import os
from pathlib import Path
import sys

MAX_FILES = 200000
MAX_NOTICE = 8*1024*1024
MAX_TOTAL = 64*1024*1024
MANIFESTS = ("app/manifest.json","runtime/manifest.json",
             "app/share/manifest.json","runtime/share/manifest.json")


def inventory(stage, output):
    stage=Path(stage).resolve(strict=True)
    output=Path(output)
    if output.exists():
        raise ValueError("Inventory destination already exists.")
    output.mkdir()
    identities=[]
    missing=[]
    total=count=0
    for tree in ("app","runtime"):
        root=stage/tree
        if root.is_symlink() or not root.is_dir():
            raise ValueError("Missing reviewed package root.")
        for base, dirs, files in os.walk(root,followlinks=False):
            dirs.sort()
            for filename in sorted(files):
                count+=1
                if count>MAX_FILES:
                    raise ValueError("Distribution inventory exceeds file limit.")
                path=Path(base)/filename
                name=path.relative_to(stage).as_posix()
                parts=name.lower().split("/")
                basename=parts[-1]
                notice=any(part in {"license","licenses","licence","licences"} for part in parts[:-1]) or (
                    any(basename.startswith(prefix) for prefix in ("license","licence","copying","copyright","notice"))
                    and ("share" in parts or len(parts)<=3))
                manifest=name in MANIFESTS
                if not (notice or manifest):
                    continue
                try:
                    resolved=path.resolve(strict=True)
                    if not resolved.is_relative_to(stage) or not resolved.is_file():
                        raise ValueError("License/manifest path is outside reviewed package.")
                    size=resolved.stat().st_size
                    total+=size
                    if size>MAX_NOTICE or total>MAX_TOTAL:
                        raise ValueError("Notice/manifest inventory exceeds size limit.")
                    raw=resolved.read_bytes()
                    identities.append({"path":name,"sha256":hashlib.sha256(raw).hexdigest(),"bytes":size,
                                       "kind":"manifest" if manifest else "notice"})
                    if manifest:
                        # Copy only actual bounded manifest bytes into evidence.
                        (output/(name.replace("/","-"))).write_bytes(raw)
                except (OSError,RuntimeError):
                    # A dangling or unreadable notice is publication-review
                    # evidence; do not read outside the stage or hide it.
                    missing.append(name)
    report={"regular_or_linked_files_seen":count,"evidence_bytes":total,
            "entries":identities,
            "notice_count":sum(row["kind"]=="notice" for row in identities),
            "manifest_paths":[row["path"] for row in identities if row["kind"]=="manifest"],
            "unreadable_notice_or_manifest_paths":missing,
            "corresponding_source_verified":False}
    (output/"distribution-inventory.json").write_text(json.dumps(report,indent=2,sort_keys=True)+"\n")
    print("Distribution evidence:",report["notice_count"],"notice files;",report["manifest_paths"],
          "source completeness still requires review",flush=True)
    return report


if __name__=="__main__":
    if len(sys.argv)!=3: raise SystemExit("Usage: prusa3_distribution_inventory.py REVIEWED_STAGE OUTPUT")
    inventory(sys.argv[1],sys.argv[2])
