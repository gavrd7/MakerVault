"""Assemble a review-only application corresponding-source companion.

No signed GNOME binary runtime, vendor data or build-only binary tools are
included. The exact recipe, local patches, manifests and source input archives
are retained. This is evidence for review, not a legal or publication approval.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import gzip
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import tarfile
import zipfile

from scripts.prusa3_source_review import (
    read_evidence, records, retrieve, sha_file, MAX_NOTICE, MAX_NOTICE_TOTAL,
)

RECIPE_SHA="0721df544c1a87234233d6ad27e63e903308f9e99c8de317893dd63d05a7b1bb"
RECIPE_URL="https://codeload.github.com/flathub/com.prusa3d.PrusaSlicer/tar.gz/5bc156ff320708c09ec622edd8c48527050b9aa6"
PATCH_SHA="63f8687422653e865db84b55bc5a8ea029e6dca7a21a17f2b37e6fca266f3578"
SOURCE_GIT="e45e1e9d08781ef3aac1bfaed6af4be1e14b23fb"
SKIP_NAMES={"cmake-3.27.0-linux-x86_64.tar.gz":"build-only binary tool",
            "mold-3.0.0-x86_64-linux.tar.gz":"build-only binary tool",
            "matdb.zip":"publisher-direct vendor data"}
SOURCE_EXTRAS={"glu-glu-9.0.2.tar.bz2":"include/GL/glu.h",
               "lua-5.4.8.tar.gz":"doc/readme.html"}


def source_name(row):
    return "PrusaSlicer-exact-source.tar.gz" if row["type"]=="git" else row["url"].rsplit("/",1)[-1]


def notice_payloads(source, row):
    expected={n["path"]:n["sha256"] for n in row.get("notices",[])}
    found={}
    extra=SOURCE_EXTRAS.get(source_name(row))
    def wanted(name):
        return name in expected or (extra is not None and name.endswith("/"+extra))
    def add(name, raw):
        if len(raw)>MAX_NOTICE or name in found:
            raise ValueError("Invalid notice payload")
        digest=hashlib.sha256(raw).hexdigest()
        if name in expected and digest!=expected[name]:
            raise ValueError("Notice differs from exact source review")
        found[name]=(digest,raw)
    if zipfile.is_zipfile(source):
        with zipfile.ZipFile(source) as archive:
            for member in archive.infolist():
                if not member.is_dir() and wanted(member.filename):
                    if member.file_size>MAX_NOTICE:raise ValueError("Notice too large")
                    add(member.filename,archive.read(member))
    else:
        with tarfile.open(source,"r|*") as archive:
            for member in archive:
                if member.isfile() and wanted(member.name):
                    if member.size>MAX_NOTICE:raise ValueError("Notice too large")
                    with archive.extractfile(member) as stream:add(member.name,stream.read(MAX_NOTICE+1))
    if set(expected)-set(found) or (extra and not any(n.endswith("/"+extra) for n in found)):
        raise ValueError("Exact source notice missing")
    if not found or sum(len(x[1]) for x in found.values())>MAX_NOTICE_TOTAL:
        raise ValueError("Missing or oversized notice collection")
    return found


def build(evidence, work, output):
    app,runtime=read_evidence(evidence)
    rows,local=records(app,app=True)
    work.mkdir()
    cache=work/"inputs"
    cache.mkdir()
    selected=[row for row in rows if source_name(row) not in SKIP_NAMES]
    omitted=[{**row,"reason":SKIP_NAMES[source_name(row)]} for row in rows if source_name(row) in SKIP_NAMES]
    if len(rows)!=58 or len(selected)!=55 or len(omitted)!=3:
        raise ValueError("Unexpected reviewed build input inventory")
    with ThreadPoolExecutor(max_workers=4) as pool:
        exact=list(pool.map(lambda row:retrieve(row,cache),selected))
    if any(row.get("status") not in {"verified","verified_git_tree"} for row in exact):
        raise ValueError("Exact source inputs unavailable: "+str([source_name(r) for r in exact if r.get("status") not in {"verified","verified_git_tree"}]))
    recipe=work/"publisher-recipe.tar.gz"
    subprocess.run(["curl","-fsSL","--proto","=https","--proto-redir","=https","--max-time","90",
                    "--max-filesize","20971520","-o",str(recipe),RECIPE_URL],check=True,timeout=100)
    if sha_file(recipe)!=RECIPE_SHA:
        raise ValueError("Publisher recipe digest mismatch")
    with zipfile.ZipFile(evidence) as archive:
        patch=archive.read("prusa-recipe.patch")
        if hashlib.sha256(patch).hexdigest()!=PATCH_SHA:raise ValueError("Exact recipe patch missing")
        manifests={name:archive.read(name) for name in ("app-manifest.json","runtime-manifest.json","prusa-build-provenance.txt")}
    root=Path(__file__).resolve().parent.parent
    index={"source_commit":SOURCE_GIT,"publisher_recipe_sha256":RECIPE_SHA,"recipe_patch_sha256":PATCH_SHA,
           "included_sources":[],"excluded_inputs":omitted,"local_recipe_records":local,
           "review_only":True,"publication_approved":False,"corresponding_source_verified":False}
    notice_total=0
    with output.open("xb") as raw,gzip.GzipFile(filename="",mode="wb",fileobj=raw,mtime=0) as gz:
        with tarfile.open(fileobj=gz,mode="w|",format=tarfile.PAX_FORMAT) as tar:
            def bytes_entry(name,data):
                ent=tarfile.TarInfo(name);ent.mode=0o644;ent.size=len(data)
                tar.addfile(ent,io.BytesIO(data))
            def file_entry(name,path):
                ent=tarfile.TarInfo(name);ent.mode=0o644;ent.size=path.stat().st_size
                with path.open("rb") as f:tar.addfile(ent,f)
            file_entry("recipe/publisher-recipe.tar.gz",recipe)
            bytes_entry("recipe/prusa-recipe.patch",patch)
            for name,data in manifests.items():bytes_entry("recipe/"+name,data)
            for path in (".github/workflows/prusa-3-relocatable-build.yml",
                         "slicer_worker/prusa3_candidate_repackage.py","slicer_worker/prusa3_split_distribution.py",
                         "scripts/prusa3_source_review.py","scripts/prusa3_companion_review.py",
                         "docker/licenses/prusa3/PrusaSlicer-AGPL-3.0.txt",
                         "docs/development/prusa3-release-review.md"):
                file_entry("makervault/"+path,root/path)
            for row in exact:
                name=source_name(row)
                identity=row["identity"]
                source=cache/(name if row["type"]=="git" else identity)
                dest=f"sources/{identity}/{name}"
                file_entry(dest,source)
                result={**row,"archive_path":dest,"notice_payloads":[]}
                for original,(digest,data) in notice_payloads(source,row).items():
                    notice_total+=len(data)
                    if notice_total>128*1024*1024:raise ValueError("Total source notices exceed budget")
                    # Use an index, not archive-controlled paths, to store notices.
                    n=f"notices/{identity}/{len(result['notice_payloads']):04d}-{PurePosixPath(original).name}"
                    bytes_entry(n,data)
                    result["notice_payloads"].append({"original_path":original,"path":n,"sha256":digest})
                index["included_sources"].append(result)
            bytes_entry("source-companion-index.json",json.dumps(index,sort_keys=True,indent=2).encode())
            bytes_entry("README.txt",b"REVIEW ONLY. No permanent publication approved. This package retains exact app source archives, recipe and patch, build instructions and source notices. The source-companion index identifies every archive and exact upstream URL. Restore archive filenames to the source locations in the pinned recipe and apply the recorded patch; the verified SDK and runtime are obtained from Flathub, and the three omitted build-only binary/vendor inputs are obtained directly from their exact publisher locations. The application-only binary does not redistribute the GNOME runtime, its loader, or the vendor matdb archive. Review application/static dependency notices and applicable source delivery obligations before publishing.\n")
    print("Application companion review:",json.dumps({"sha256":sha_file(output),"bytes":output.stat().st_size,
          "source_archives":len(exact),"excluded_inputs":len(omitted),
          "notice_payloads":sum(len(x["notice_payloads"]) for x in index["included_sources"])},sort_keys=True))
    (work/"source-companion-index.json").write_text(json.dumps(index,sort_keys=True,indent=2))


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("evidence",type=Path)
    parser.add_argument("work",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    build(args.evidence,args.work,args.output)
