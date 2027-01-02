"""Independent byte review of the exact temporary app/source artifacts.

No execution, no write into an engine store, no publication.
"""
import gzip
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import tarfile
import zipfile

from slicer_worker.prusa3_release_policy import REVIEWED_SPLIT_PACKAGE, APPROVED_ASSET, SPLIT_PACKAGE
from slicer_worker.prusa3_worker_contract import REVIEWED
from slicer_worker.prusa3_candidate_staging import _checked_members, BINARY
from scripts.prusa3_source_review import sha_file, APP_MANIFEST_SHA, RUNTIME_MANIFEST_SHA
from scripts.prusa3_companion_review import RECIPE_SHA, PATCH_SHA, SKIP_NAMES, source_name

APP_ZIP_SHA="65e26fa2afc31efa1186610c9d938a6b3be88e2533e655a06584d31ce291eb23"
SOURCE_ZIP_SHA="9cca2c17c8ff7de954e5b95222de265d4ead4d2e49440dc59f59a867710c05b9"
SOURCE_SHA="6dcc57973e9b75610392c84d790e288b0cc55546db5b37a5a6096a6475532a58"
SOURCE_SIZE=647389557
MAX_INDEX=4*1024*1024


def unique_member(archive,basename):
    matches=[n for n in archive.namelist() if n.rsplit("/",1)[-1]==basename]
    if len(matches)!=1:
        raise ValueError("Missing or ambiguous review member: "+basename)
    return matches[0]


def copy_member(archive,name,target,size):
    name=unique_member(archive,name)
    if archive.getinfo(name).file_size!=size:
        raise ValueError("Unexpected review archive size")
    with archive.open(name) as src, target.open("xb") as out:
        shutil.copyfileobj(src,out,1024*1024)


def check_source(source,index_bytes):
    if len(index_bytes)>MAX_INDEX:
        raise ValueError("Source index exceeds bounds")
    index=json.loads(index_bytes)
    original=Path(__file__).resolve().parent.parent/"docs/development/prusa3-source-review-index.json.gz"
    with gzip.open(original,"rb") as stream:previous=json.load(stream)
    def key(row):return row["type"],row["url"],row["identity"]
    rows=previous["app_amd64_remote"]
    known={key(row):row for row in rows}
    included=index["included_sources"]
    excluded=index["excluded_inputs"]
    if (len(included)!=55 or len(excluded)!=3 or
            {key(row) for row in included+excluded}!=set(known) or
            {source_name(row) for row in excluded}!=set(SKIP_NAMES) or
            index["review_only"] is not True or index["publication_approved"] is not False):
        raise ValueError("Unexpected source companion input inventory")
    expected={"recipe/publisher-recipe.tar.gz":RECIPE_SHA,
              "recipe/prusa-recipe.patch":PATCH_SHA,
              "recipe/app-manifest.json":APP_MANIFEST_SHA,
              "recipe/runtime-manifest.json":RUNTIME_MANIFEST_SHA,
              "source-companion-index.json":hashlib.sha256(index_bytes).hexdigest(),
              "makervault/docker/licenses/prusa3/PrusaSlicer-AGPL-3.0.txt":"282751b8c98ee9e445346eb57a992c9ecbe25ed8dd554df046777313e19b10f9"}
    notice_count=0
    for row in included:
        prior=known[key(row)]
        if source_name(row) in SKIP_NAMES or row["status"] not in {"verified","verified_git_tree"}:
            raise ValueError("Unexpected source entry")
        path=f"sources/{row['identity']}/{source_name(row)}"
        if path!=row["archive_path"] or path in expected:
            raise ValueError("Unexpected archive path")
        expected[path]=row["archive_sha256"] if row["type"]=="git" else row["identity"]
        if row["type"]=="git" and row.get("gitlinks")!=[]:
            raise ValueError("Unverified Git link")
        old_notices={n["path"]:n["sha256"] for n in prior.get("notices",[])}
        new_notices={n["original_path"]:n["sha256"] for n in row["notice_payloads"]}
        if any(new_notices.get(k)!=v for k,v in old_notices.items()):
            raise ValueError("Original source notice differs from earlier review")
        for notice in row["notice_payloads"]:
            p=notice["path"]
            if p in expected or not p.startswith(f"notices/{row['identity']}/"):
                raise ValueError("Unexpected notice path")
            expected[p]=notice["sha256"]
            notice_count+=1
    if notice_count!=530:
        raise ValueError("Source companion notice count differs")
    seen=set()
    with tarfile.open(source,"r|gz") as tar:
        for member in tar:
            p=PurePosixPath(member.name)
            name=member.name
            if (not member.isfile() or p.is_absolute() or ".." in p.parts or
                    name in seen or p.as_posix()!=name or len(seen)>=1000):
                raise ValueError("Invalid source archive member")
            seen.add(name)
            if name in expected:
                with tar.extractfile(member) as stream:
                    if hashlib.file_digest(stream,"sha256").hexdigest()!=expected[name]:
                        raise ValueError("Source or notice hash differs: "+name)
            elif name.startswith(("sources/","notices/")):
                raise ValueError("Unindexed source or notice")
    if set(expected)-seen:
        raise ValueError("Source archive missing indexed member")
    return {"source_archives":len(included),"notice_payloads":notice_count,"verified_members":len(expected)}


def review(app_zip,source_zip,work):
    if APPROVED_ASSET is not None or SPLIT_PACKAGE is not None:
        raise ValueError("Review-only approval gate changed")
    if sha_file(app_zip)!=APP_ZIP_SHA or sha_file(source_zip)!=SOURCE_ZIP_SHA:
        raise ValueError("Outer archive differs from recorded GitHub digest")
    work.mkdir()
    app=work/"app.tar.gz"
    source=work/"source.tar.gz"
    with zipfile.ZipFile(app_zip) as archive:
        if len(archive.namelist())!=len(set(archive.namelist())):
            raise ValueError("Duplicate app review ZIP paths")
        copy_member(archive,"prusa3-app-only.tar.gz",app,REVIEWED_SPLIT_PACKAGE[1])
        proof_name=unique_member(archive,"split-review-identity.json")
        if archive.getinfo(proof_name).file_size>MAX_INDEX:
            raise ValueError("App review receipt exceeds bounds")
        proof=json.loads(archive.read(proof_name))
        if (proof["app_sha256"],proof["app_size"],proof["tree_sha256"])!=REVIEWED_SPLIT_PACKAGE:
            raise ValueError("App review receipt differs")
    if sha_file(app)!=REVIEWED_SPLIT_PACKAGE[0]:
        raise ValueError("App package digest differs")
    with tarfile.open(app,"r:gz") as tar:
        _checked_members(tar,application_only=True)
        with tar.extractfile(BINARY) as stream:
            if hashlib.file_digest(stream,"sha256").hexdigest()!=REVIEWED.binary_sha256:
                raise ValueError("Native application digest differs")
    with zipfile.ZipFile(source_zip) as archive:
        if len(archive.namelist())!=len(set(archive.namelist())):
            raise ValueError("Duplicate source review ZIP paths")
        copy_member(archive,"prusa3-app-source-companion-review.tar.gz",source,SOURCE_SIZE)
        index_names=[n for n in archive.namelist() if n.endswith("/source-companion-index.json") or n=="source-companion-index.json"]
        if len(index_names)!=1 or archive.getinfo(index_names[0]).file_size>MAX_INDEX:
            raise ValueError("Source review index unavailable")
        index_bytes=archive.read(index_names[0])
    if sha_file(source)!=SOURCE_SHA:
        raise ValueError("Source companion archive digest differs")
    result=check_source(source,index_bytes)
    print("Independent application and source artifact checks:",json.dumps({
        **result,"app_sha256":REVIEWED_SPLIT_PACKAGE[0],"source_sha256":SOURCE_SHA,
        "publication_approved":False},sort_keys=True))


if __name__=="__main__":
    import sys
    review(*(Path(p) for p in sys.argv[1:]))
