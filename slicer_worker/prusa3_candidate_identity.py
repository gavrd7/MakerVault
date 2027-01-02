"""Candidate receipt for reviewed relocatable Prusa 3 packages.

No source build is automatically official/signed or admitted. A reviewed archive
digest must separately be approved for install; these helpers validate the
bounded provenance schema and immutable payload identity.
"""
from dataclasses import dataclass
import hashlib
import json
import re
from pathlib import Path

VERSION="3.0.0-beta1"
SOURCE="e45e1e9d08781ef3aac1bfaed6af4be1e14b23fb"
RECIPE="5bc156ff320708c09ec622edd8c48527050b9aa6"
RUNTIME="18d6cb3c63a9e3578f1ae8607f67c8889bce00df7d7b57b60b282a9947a3bc1a"
HEX=re.compile(r"[a-f0-9]{64}")
MAX_PACKAGE=2*1024*1024*1024


class CandidateIdentityError(ValueError):
    pass


def sha256_file(path):
    path=Path(path)
    if path.is_symlink() or not path.is_file():
        raise CandidateIdentityError("Candidate file is unavailable.")
    digest=hashlib.sha256()
    count=0
    with path.open("rb") as stream:
        while data:=stream.read(1024*1024):
            count+=len(data)
            if count>MAX_PACKAGE:
                raise CandidateIdentityError("Candidate payload is too large.")
            digest.update(data)
    if count==0:
        raise CandidateIdentityError("Candidate payload is empty.")
    return digest.hexdigest(),count


@dataclass(frozen=True)
class CandidateReceipt:
    version:str
    source_commit:str
    recipe_commit:str
    runtime_commit:str
    sdk_commit:str
    recipe_patch_sha256:str
    binary_sha256:str
    loader_sha256:str
    archive_sha256:str
    archive_size:int

    @classmethod
    def parse(cls, document):
        fields=set(cls.__dataclass_fields__)
        if not isinstance(document,dict) or set(document)!=fields:
            raise CandidateIdentityError("Malformed candidate receipt.")
        identity=(document["version"],document["source_commit"],document["recipe_commit"],document["runtime_commit"])
        if identity!=(VERSION,SOURCE,RECIPE,RUNTIME):
            raise CandidateIdentityError("Unknown source/build runtime identity.")
        for key in ("sdk_commit","recipe_patch_sha256","binary_sha256","loader_sha256","archive_sha256"):
            if not isinstance(document[key],str) or not HEX.fullmatch(document[key]):
                raise CandidateIdentityError("Missing exact candidate digest.")
        if type(document["archive_size"]) is not int or not 0<document["archive_size"]<=MAX_PACKAGE:
            raise CandidateIdentityError("Candidate archive exceeds limits.")
        return cls(**document)

    def verify_archive(self, archive, *, approved_digest):
        # A self-authored receipt is not an approval; caller must supply a
        # separately reviewed pinned archive digest, not a browser-provided value.
        if (not isinstance(approved_digest,str) or not HEX.fullmatch(approved_digest)
                or self.archive_sha256!=approved_digest
                or sha256_file(archive)!=(approved_digest,self.archive_size)):
            raise CandidateIdentityError("Candidate archive is not the reviewed identity.")

    def verify_extracted_runtime(self, root):
        root=Path(root)
        paths=[root,root/"app",root/"app/bin",root/"app/resources",root/"app/resources/presets"]
        if any(path.is_symlink() or not path.is_dir() for path in paths):
            raise CandidateIdentityError("Candidate runtime path is invalid.")
        if sha256_file(root/"app/bin/slic3r-app-launcher")[0]!=self.binary_sha256:
            raise CandidateIdentityError("Candidate executable differs from reviewed archive.")
        if sha256_file(root/"app/bin/ld-linux-x86-64.so.2")[0]!=self.loader_sha256:
            raise CandidateIdentityError("Candidate loader differs from reviewed archive.")
