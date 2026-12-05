#!/usr/bin/env python3
"""Read-only defined-symbol evidence from the shipped Orca application ELF.

A matching symbol is evidence of a definition in this binary, not proof of an
exact source archive or licence. Stripping, inlining and visibility can hide
symbols; no match never proves absence. Undefined imports are excluded.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess

# Conservative namespace/API anchors. Some names can also occur in wrappers.
PATTERNS = {
    "Boost": r"\bboost::",
    "CGAL": r"\bCGAL::",
    "Qhull": r"\b(?:qh_|orgQhull::)",
    "SolveSpace": r"\b(?:Slvs_|SolveSpace::)",
    "TBB": r"\btbb::",
    "OpenVDB": r"\bopenvdb(?:::|_)",
    "Blosc": r"\bblosc_",
    "OpenEXR/Imath": r"\b(?:Imf(?:_[0-9_]+)?|Imath(?:_[0-9_]+)?)::",
    "OCCT": r"\b(?:BRepBuilderAPI_|BRepAlgoAPI_|TopoDS_|Geom_)",
    "Draco": r"\bdraco::",
    "OpenCV": r"\bcv::",
    "GMP": r"\b__gmp",
    "MPFR": r"\bmpfr_",
    "Eigen": r"\bEigen::",
    "Cereal": r"\bcereal::",
    "GLFW": r"\bglfw[A-Z]",
    "NLopt": r"\b(?:nlopt_|nlopt::)",
    "libnoise": r"\bnoise::(?:module|model|utils)::",
    "CURL": r"\bcurl_(?:easy|multi|share|global|version)",
    "wxWidgets": r"\bwx(?:Window|String|App|Frame|Event|Dialog|Bitmap|Object)(?:::|[A-Z])",
    "OpenSSL": r"\b(?:SSL_|OPENSSL_|EVP_|X509_|BIO_|CRYPTO_)",
    "JPEG": r"\b(?:jpeg_|tj(?:Init|Compress|Decompress))",
    "PNG": r"\bpng_(?:create|read|write|set|get|destroy)",
    "zlib": r"\b(?:deflate(?:Init|End|Reset)?|inflate(?:Init|End|Reset)?|zlibVersion|crc32)\b",
    "Assimp": r"\b(?:Assimp::|aiImportFile|aiReleaseImport)",
    "DataChannel": r"\brtc::(?:PeerConnection|DataChannel|IceTransport)",
    "usrsctp": r"\busrsctp_",
    "libjuice": r"\bjuice_",
    "Expat": r"\bXML_(?:Parser|Parse|SetElementHandler|GetErrorCode)",
    "FFmpeg": r"\b(?:avcodec_|avformat_|avutil_|sws_)",
    "CPython": r"\bPy(?:_Initialize|_Finalize|Object_|Unicode_|Long_|Import_)",
}
COMPILED = {name: re.compile(pattern) for name, pattern in PATTERNS.items()}
DEFINED = re.compile(r"^[0-9a-fA-F]+\s+[A-Za-z?]\s+(.+)$")


def classify(lines):
    counts = dict.fromkeys(PATTERNS, 0)
    examples = {name: [] for name in PATTERNS}
    total = 0
    for line in lines:
        match = DEFINED.match(line.strip())
        if not match:
            continue
        total += 1
        symbol = match.group(1)
        for name, pattern in COMPILED.items():
            if pattern.search(symbol):
                counts[name] += 1
                if len(examples[name]) < 5 and symbol not in examples[name]:
                    examples[name].append(symbol[:300])
    return {"defined_symbols_examined": total,
            "groups": {name: {"matching_definitions": counts[name],
                              "examples": examples[name]} for name in PATTERNS}}


def inspect(path):
    with path.open("rb") as source:
        if source.read(4) != b"\x7fELF":
            raise ValueError(f"not ELF: {path}")
    sections = subprocess.run(["readelf", "-SW", str(path)], check=True,
                              capture_output=True, text=True)
    reports = {}
    for label, flag, section in (
        ("regular", [], ".symtab"), ("dynamic", ["-D"], ".dynsym"),
    ):
        present = bool(re.search(r"\]\s+" + re.escape(section) + r"\s", sections.stdout))
        if not present:
            reports[label] = {"table_present": False, **classify([])}
            continue
        result = subprocess.run(["nm", *flag, "--defined-only", "--demangle", str(path)],
                                check=True, capture_output=True, text=True, errors="replace")
        reports[label] = {"table_present": True, **classify(result.stdout.splitlines())}
    with path.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    return {"sha256": digest, "tables": reports}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    target = args.root / "bin/orca-slicer"
    if not target.is_file() or target.is_symlink():
        parser.error("expected regular bin/orca-slicer in immutable payload")
    result = {"path": "bin/orca-slicer", **inspect(target),
              "interpretation": "Defined-symbol indicators only; absence is not proof of absence. Tables may overlap and counts must not be summed."}
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    for label, table in result["tables"].items():
        print(f"{label}: table_present={table['table_present']}; defined_symbols_examined={table['defined_symbols_examined']}")
        for name, entry in table["groups"].items():
            if entry["matching_definitions"]:
                print(f"  {name}: {entry['matching_definitions']} defined-symbol indicators")


if __name__ == "__main__":
    main()
