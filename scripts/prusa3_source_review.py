"""Review-only retrieval of the exact Prusa 3 application build inputs.

Only the known independently rehashed app manifest is accepted. Downloaded
source/build-tool archives are never executed or extracted. The report and
notice hashes are evidence, not an assertion of corresponding-source
completeness or permission to redistribute. No release uploads occur.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import shutil
import tarfile
from urllib.parse import urlsplit
import zipfile

APP_MANIFEST_SHA="ba6302d1ad63ce35c324fdb006795c3712eb164e059419136e69b29a70ae3821"
RUNTIME_MANIFEST_SHA="5fcbbb3219f30d6f7aefab554c6eccb49b1bb0f820ccba98ea116ef8914d4c9a"
PRUSA_SOURCE="e45e1e9d08781ef3aac1bfaed6af4be1e14b23fb"
MAX_INPUT=512*1024*1024
MAX_NOTICE=4*1024*1024
MAX_MEMBERS=500000
MAX_NOTICE_TOTAL=32*1024*1024
MAX_APP_INPUT_BYTES=3*1024*1024*1024


def sha_file(path):
    h=hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""):
            h.update(chunk)
    return h.hexdigest()


def read_evidence(path):
    with zipfile.ZipFile(path) as evidence:
        for name,digest in (("app-manifest.json",APP_MANIFEST_SHA),("runtime-manifest.json",RUNTIME_MANIFEST_SHA)):
            if evidence.getinfo(name).file_size>4*1024*1024:
                raise ValueError("Manifest exceeds bounds.")
            data=evidence.read(name)
            if hashlib.sha256(data).hexdigest()!=digest:
                raise ValueError("Manifest differs from exact reviewed native package.")
            if name.startswith("app"):
                app=json.loads(data)
            else:
                runtime=json.loads(data)
    return app,runtime


def records(document, *, app=False):
    """Source records retain original source identity, do not guess versions."""
    results={}
    local=[]
    for module in document["modules"]:
        for row in module.get("sources",[]):
            if app and (row.get("only-arches") and "x86_64" not in row["only-arches"]
                        or "x86_64" in row.get("skip-arches",[])):
                continue
            if "url" not in row:
                local.append({"module":module["name"],"type":row["type"],"path":row.get("path")})
                continue
            url=row["url"]
            parsed=urlsplit(url)
            if parsed.scheme!="https" or not parsed.hostname or parsed.username or parsed.password or parsed.fragment:
                raise ValueError("Unreviewed source transport.")
            if row["type"]=="git":
                identity=row.get("commit","")
                if not re.search(r"[a-f0-9]{40}$",identity):
                    raise ValueError("Unpinned Git source.")
            elif row["type"] in ("file","archive"):
                identity=row.get("sha256","")
                if not re.fullmatch(r"[a-f0-9]{64}",identity):
                    raise ValueError("Unpinned archive source.")
            else:
                raise ValueError("Unknown remote source type.")
            key=(row["type"],url,identity)
            value=results.setdefault(key,{"type":row["type"],"url":url,"identity":identity,"modules":[]})
            value["modules"].append(module["name"])
    return list(results.values()),local


def notice_path(name):
    p=PurePosixPath(name)
    if p.is_absolute() or ".." in p.parts or len(p.parts)>6:
        return False
    return p.name.lower().startswith(("license","licence","copying","copyright","notice"))


def scan_notices(path):
    """Inventory bounded notice files without writing archive member paths."""
    found=[]
    notice_bytes=0
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            infos=archive.infolist()
            if len(infos)>MAX_MEMBERS:
                raise ValueError("Source archive exceeds inventory member limit.")
            for info in infos:
                if not info.is_dir() and notice_path(info.filename) and info.file_size<=MAX_NOTICE:
                    with archive.open(info) as f: raw=f.read(MAX_NOTICE+1)
                    if len(raw)>MAX_NOTICE: raise ValueError("Source notice exceeds limit.")
                    notice_bytes+=len(raw)
                    if notice_bytes>MAX_NOTICE_TOTAL: raise ValueError("Source notice inventory exceeds limit.")
                    found.append({"path":info.filename,"bytes":len(raw),"sha256":hashlib.sha256(raw).hexdigest()})
    elif tarfile.is_tarfile(path):
        with tarfile.open(path,"r|*") as archive:
            for index,info in enumerate(archive):
                if index>=MAX_MEMBERS:
                    raise ValueError("Source archive exceeds inventory member limit.")
                if info.isfile() and notice_path(info.name) and info.size<=MAX_NOTICE:
                    with archive.extractfile(info) as f: raw=f.read(MAX_NOTICE+1)
                    if len(raw)>MAX_NOTICE: raise ValueError("Source notice exceeds limit.")
                    notice_bytes+=len(raw)
                    if notice_bytes>MAX_NOTICE_TOTAL: raise ValueError("Source notice inventory exceeds limit.")
                    found.append({"path":info.name,"bytes":len(raw),"sha256":hashlib.sha256(raw).hexdigest()})
    return found


def retrieve_prusa_git(row,directory):
    """Verify the exact upstream commit and archive it without checkout/build."""
    if row["url"]!="https://github.com/prusa3d/PrusaSlicer" or row["identity"]!=PRUSA_SOURCE:
        raise ValueError("Unexpected app Git source.")
    result={**row,"status":"git_unavailable"}
    checkout=directory/"prusa-source-git"
    checkout.mkdir()
    source=directory/"PrusaSlicer-exact-source.tar.gz"
    try:
        def git(*args):
            return subprocess.run(["git","-C",str(checkout),*args],check=True,
                                  capture_output=True,text=True,timeout=180).stdout.strip()
        git("init","-q")
        git("remote","add","origin",row["url"]+".git")
        git("-c","http.version=HTTP/1.1","fetch","--depth=1","--no-tags","origin",PRUSA_SOURCE)
        if git("rev-parse","FETCH_HEAD")!=PRUSA_SOURCE:
            raise ValueError("Upstream source commit mismatch.")
        links=[line for line in git("ls-tree","-r","FETCH_HEAD").splitlines()
               if line.startswith("160000 ")]
        result["gitlinks"]=links
        if links:
            result["status"]="gitlinks_require_review"
            return result
        git("archive","--format=tar.gz","--prefix=PrusaSlicer-e45e1e9d/",
            "--output="+str(source.resolve()),"FETCH_HEAD")
        result.update(status="verified_git_tree",archive_sha256=sha_file(source),
                      bytes=source.stat().st_size,notices=scan_notices(source))
        return result
    except (subprocess.SubprocessError, OSError, ValueError,tarfile.TarError):
        return result
    finally:
        # The archived source, not the temporary git history, is the input.
        shutil.rmtree(checkout,ignore_errors=True)


def retrieve(row,directory):
    result={**row,"status":"unavailable"}
    if row["type"]=="git":
        return retrieve_prusa_git(row,directory)
    path=directory/row["identity"]
    if not path.exists():
        temporary=path.with_suffix(".part")
        try:
            # No shell, credential or unreviewed manifest input. The known
            # publisher archive URL may use HTTPS CDN redirects.
            proc=subprocess.run(["curl","--fail","--silent","--show-error","--location",
                "--proto","=https","--proto-redir","=https","--connect-timeout","10",
                "--max-time","90","--max-filesize",str(MAX_INPUT),"--output",str(temporary),row["url"]],
                capture_output=True,timeout=100)
            if proc.returncode:
                result["curl_exit"]=proc.returncode
                return result
            if not temporary.is_file() or temporary.stat().st_size>MAX_INPUT:
                return result
            if sha_file(temporary)!=row["identity"]:
                result["status"]="digest_mismatch"
                return result
            temporary.replace(path)
        except subprocess.TimeoutExpired:
            result["status"]="timeout"
            return result
        finally:
            temporary.unlink(missing_ok=True)
    if path.stat().st_size>MAX_INPUT or sha_file(path)!=row["identity"]:
        result["status"]="digest_mismatch"
        return result
    result.update(status="verified",bytes=path.stat().st_size)
    # Inventory notices only. Build-only binary tools and proprietary
    # catalogue data are not claimed to be redistributable source.
    try:
        result["notices"]=scan_notices(path)
    except (ValueError,OSError,tarfile.TarError,zipfile.BadZipFile):
        result["notice_scan_unavailable"]=True
    return result


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("evidence_zip",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--retrieve-app",action="store_true")
    args=parser.parse_args()
    app,runtime=read_evidence(args.evidence_zip)
    app_remote,app_local=records(app,app=True)
    runtime_remote,runtime_local=records(runtime)
    args.output.mkdir(exist_ok=False)
    if args.retrieve_app:
        cache=args.output/"review-inputs"
        cache.mkdir()
        # This reviewed manifest's app-only inputs are manageable. Bound
        # batches and total retained bytes rather than following arbitrary
        # runtime source URLs or filling the CI runner.
        done=[]
        for offset in range(0,len(app_remote),4):
            batch=app_remote[offset:offset+4]
            used=sum(p.stat().st_size for p in cache.iterdir() if p.is_file())
            if used+len(batch)*MAX_INPUT>MAX_APP_INPUT_BYTES or shutil.disk_usage(cache).free<2*MAX_INPUT:
                done.extend({**row,"status":"review_budget_reached"} for row in app_remote[offset:])
                break
            with ThreadPoolExecutor(max_workers=4) as pool:
                done.extend(pool.map(lambda row:retrieve(row,cache),batch))
        app_remote=done
    report={"app_manifest_sha256":APP_MANIFEST_SHA,"runtime_manifest_sha256":RUNTIME_MANIFEST_SHA,
        "app_amd64_remote":app_remote,"app_local":app_local,"runtime_remote":runtime_remote,
        "runtime_local":runtime_local,"corresponding_source_verified":False,
        "publication_approved":False}
    (args.output/"source-review-index.json").write_text(json.dumps(report,indent=2,sort_keys=True)+"\n")
    from collections import Counter
    print("App remote records:",len(app_remote),Counter(row.get("status","indexed") for row in app_remote))
    print("Runtime remote source identities:",len(runtime_remote),"local records:",len(runtime_local))
    print("Review only: no publication or final source-completeness claim.")


if __name__=="__main__":
    main()
