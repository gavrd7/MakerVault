"""Fail-closed helpers for the manual future Orca compatibility release pipeline.

The per-release manifest is reviewed source control, not an automatic licence
determination. Historical source reconstruction workflows are deliberately separate.
"""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import tarfile
from urllib.parse import urlsplit

VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")
SHA = re.compile(r"[a-f0-9]{64}")
COMMIT = re.compile(r"[a-f0-9]{40}")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,179}")
RELEASE = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+-mv[1-9][0-9]*")
MAX_ASSET = 2 * 1024**3
TARGET = "src/libslic3r/PrintConfig.cpp"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], text=True).strip()


def relative(value):
    require(isinstance(value, str) and value and "\\" not in value and
            not any(ord(c) < 32 for c in value), "Unsafe relative path")
    p = PurePosixPath(value)
    require(not p.is_absolute() and ".." not in p.parts and p.as_posix() == value
            and value != ".", "Unsafe relative path")
    return p


def inside(root, name):
    p = Path(root) / relative(name)
    require(p.resolve().is_relative_to(Path(root).resolve()), "Path escapes checkout")
    return p


def manifest(path, release):
    require(RELEASE.fullmatch(release), "Invalid compatibility release")
    data = json.loads(Path(path).read_text())
    require(isinstance(data, dict) and set(data) == {
        "release", "upstream", "patch", "patch_sha256", "sources", "review_requirements"
    }, "Unexpected manifest fields")
    require(data["release"] == release, "Manifest release mismatch")
    require(isinstance(data["upstream"], str) and COMMIT.fullmatch(data["upstream"]),
            "Pin the exact upstream commit")
    patch = relative(data["patch"])
    require(patch.parts[:2] == ("scripts", "orca-release-manifests") and
            patch.suffix == ".patch", "Use a reviewed patch in the manifest directory")
    require(isinstance(data["patch_sha256"], str) and SHA.fullmatch(data["patch_sha256"]),
            "Pin the reviewed patch SHA-256")
    require(isinstance(data["sources"], list) and data["sources"], "Explicit source inventory required")
    names = set()
    for item in data["sources"]:
        require(isinstance(item, dict) and set(item) == {"name", "url", "sha256", "provenance"},
                "Invalid source entry")
        name = item["name"]
        require(isinstance(name, str) and NAME.fullmatch(name) and name not in names,
                "Unsafe or duplicate source name")
        names.add(name)
        u = urlsplit(item["url"])
        require(u.scheme == "https" and u.hostname and not u.username and not u.password
                and not u.fragment, "Use an HTTPS source URL")
        require(isinstance(item["sha256"], str) and SHA.fullmatch(item["sha256"]),
                "Pin every supplementary source")
        require(isinstance(item["provenance"], str) and item["provenance"].strip(),
                "Explain source correspondence")
    require(isinstance(data["review_requirements"], list) and data["review_requirements"]
            and all(isinstance(x, str) and x.strip() for x in data["review_requirements"]),
            "Record component-specific review requirements")
    return data


def load(root, release):
    require(RELEASE.fullmatch(release), "Invalid compatibility release")
    return manifest(Path(root) / "scripts/orca-release-manifests" / (release + ".json"), release)


def prepare(root, upstream, release, review):
    root, upstream, review = map(Path, (root, upstream, review))
    data = load(root, release)
    require(git(upstream, "rev-parse", "HEAD") == data["upstream"], "Unexpected Orca revision")
    require(not git(upstream, "status", "--porcelain"), "Upstream checkout must be clean")
    status = subprocess.check_output(["git", "-C", str(upstream), "submodule", "status", "--recursive"], text=True).rstrip("\n")
    require(not any(line.startswith(("-", "+", "U")) for line in status.splitlines()),
            "Unverified submodule checkout")
    patch = inside(root, data["patch"])
    require(patch.is_file() and digest(patch) == data["patch_sha256"], "Patch checksum mismatch")
    subprocess.run(["git", "-C", str(upstream), "apply", "--check", str(patch.resolve())], check=True)
    subprocess.run(["git", "-C", str(upstream), "apply", str(patch.resolve())], check=True)
    require(git(upstream, "diff", "--name-only") == TARGET, "Only the reviewed schema file may change")
    subprocess.run(["git", "-C", str(upstream), "diff", "--check"], check=True)
    # Refuse a patch which changes any other line, even inside PrintConfig.cpp.
    diff = git(upstream, "diff", "--unified=0", "--", TARGET)
    changes = [line for line in diff.splitlines() if line.startswith(("+", "-"))
               and not line.startswith(("+++", "---"))]
    require([line.strip() for line in changes] == ["-    def->max = 18;", "+    def->max = 30;"],
            "Unexpected compatibility patch; review a new patch policy first")
    # The context must identify the cut-retraction key, not another schema bound.
    contextual = git(upstream, "diff", "--unified=10", "--", TARGET)
    require('this->add("retraction_distances_when_cut",coFloats)' in contextual,
            "Patch does not match the cut-retraction schema")
    review.mkdir()
    build = review / "build"
    build.mkdir()
    (build / "manifest.json").write_text(json.dumps(data, indent=2) + "\n")
    (build / "makervault.patch").write_bytes(patch.read_bytes())
    (build / "applied.patch").write_text(git(upstream, "diff", "--binary") + "\n")
    (build / "submodule-commits.txt").write_text(status + "\n")
    (build / "tooling-commit.txt").write_text(git(root, "rev-parse", "HEAD") + "\n")
    # Snapshot the actual patched checkout before compilation adds generated files.
    subprocess.run(["tar", "--exclude-vcs", "-czf", str((review / "patched-source.tar.gz").resolve()),
                    "-C", str(upstream), "."], check=True)
    sources = review / "external-sources"
    sources.mkdir()
    for item in data["sources"]:
        dst = sources / item["name"]
        subprocess.run(["curl", "-fLsS", "--proto", "=https", "--proto-redir", "=https",
                        "--retry", "3", "--connect-timeout", "30", "--max-time", "1200",
                        "-o", str(dst), item["url"]], check=True)
        require(digest(dst) == item["sha256"], "Source checksum mismatch: " + item["name"])
    return data


def asset_names(release):
    require(RELEASE.fullmatch(release), "Invalid compatibility release")
    version = release.split("-mv")[0]
    # Preserve the established Linux asset naming convention; the tag identifies mv revision.
    return ("OrcaSlicer_Linux_V" + version + "_MakerVault.AppImage",
            "orca-" + release + "-source.tar.gz")


def write_checksums(directory, names):
    directory = Path(directory)
    (directory / "SHA256SUMS").write_text("".join(
        digest(directory / name) + "  " + name + "\n" for name in names))


def verify_bundle(directory, release, tooling, expected_binary=None, expected_source=None):
    directory = Path(directory)
    binary, archive = asset_names(release)
    files = {binary, archive, "SHA256SUMS"}
    require({p.name for p in directory.iterdir()} == files, "Unexpected candidate assets")
    for name in files:
        p = directory / name
        require(p.is_file() and not p.is_symlink() and 0 < p.stat().st_size < MAX_ASSET,
                "Missing or invalid asset: " + name)
    with (directory / binary).open("rb") as stream:
        require(stream.read(4) == b"\x7fELF", "Expected Linux AppImage")
    actual = {name: digest(directory / name) for name in (binary, archive)}
    require((directory / "SHA256SUMS").read_text() == "".join(
        actual[name] + "  " + name + "\n" for name in (binary, archive)), "Candidate checksum mismatch")
    if expected_binary is not None:
        require(expected_binary == actual[binary] and expected_source == actual[archive],
                "Approved asset digests do not match")
    # Inspect only regular named members; never extract an untrusted archive.
    found = {}
    seen = set()
    identity = config = None
    with tarfile.open(directory / archive, "r:gz") as tar:
        for member in tar:
            name = member.name.removeprefix("./")
            if name == ".":
                continue
            relative(name.rstrip("/"))
            require(name not in seen and (member.isfile() or member.isdir()), "Unsafe archive member")
            seen.add(name)
            if member.isfile():
                stream = tar.extractfile(member)
                found[name] = hashlib.file_digest(stream, "sha256").hexdigest()
                if name == "build/identity.json":
                    require(member.size < 65536, "Oversized identity")
                    identity = json.load(tar.extractfile(member))
                if name == "build/manifest.json":
                    require(member.size < 1024*1024, "Oversized manifest")
                    config = json.load(tar.extractfile(member))
    required = {"patched-source.tar.gz", "build/identity.json", "build/manifest.json",
                "build/makervault.patch", "build/tooling-commit.txt", "build/submodule-commits.txt",
                "build/environment.txt", "build/link-inputs.txt", "build/dependency-inventory.txt",
                "build/runtime-files.sha256", "build/runtime-elf.txt", "build/build.log",
                "build/acceptance.log", "build/build-workflow.yml", "build/release-tool.py",
                "build/build-script.sh", "build/candidate-fixtures.py", "build/candidate-probe.py",
                "build/fixture-models.py", "build/probe-wrapper.py", "build/Dockerfile.bundle",
                "build/captured-dependency-sources.tar.gz", "build/dependency-source-paths.txt",
                "build/notices.tar.gz", "build/REVIEW_REQUIRED.txt", "build/applied.patch", "build/link-configuration.tar.gz"}
    require(required <= found.keys(), "Missing source/build evidence")
    require(isinstance(config, dict) and isinstance(identity, dict), "Invalid source identity")
    require(identity == {"release": release, "upstream": config["upstream"],
                         "tooling": tooling, "binary_sha256": actual[binary]},
            "Source/binary identity mismatch")
    require(config == load(Path.cwd(), release), "Archived manifest differs from reviewed manifest")
    require(config["release"] == release and found["build/makervault.patch"] == config["patch_sha256"],
            "Source manifest or patch mismatch")
    for item in config["sources"]:
        require(found.get("external-sources/" + item["name"]) == item["sha256"],
                "Supplementary source missing or corrupt")
    return actual


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    read = sub.add_parser("manifest")
    read.add_argument("release")
    prep = sub.add_parser("prepare")
    prep.add_argument("release")
    prep.add_argument("upstream", type=Path)
    prep.add_argument("review", type=Path)
    verify = sub.add_parser("verify")
    verify.add_argument("release")
    verify.add_argument("tooling")
    verify.add_argument("directory", type=Path)
    verify.add_argument("--binary-sha")
    verify.add_argument("--source-sha")
    args = p.parse_args()
    if args.command == "manifest":
        print(json.dumps(load(Path.cwd(), args.release)))
    elif args.command == "prepare":
        prepare(Path.cwd(), args.upstream, args.release, args.review)
    else:
        require((args.binary_sha is None) == (args.source_sha is None), "Supply both approved hashes")
        print(json.dumps(verify_bundle(args.directory, args.release, args.tooling,
                                       args.binary_sha, args.source_sha)))


if __name__ == "__main__":
    main()
