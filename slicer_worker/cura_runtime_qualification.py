"""Operator-only compatibility gate for the exact minimal staged Cura runtime.

Run the repository-owned baseline fixture inside the isolated worker, after
verifying independently retained source evidence. This is a software baseline,
not a claim of complete printer/settings/painting support or permission to
submit G-code. The result belongs in trusted installer/controller storage.
"""
import argparse
import hashlib
import json
from pathlib import Path
import tempfile

from .cura_acceptance import run_staged_acceptance
from .cura_provenance import verify_cura_source_receipt
from .cura_toolpath_audit import inspect_cura_gcode_tools
from .runner import MAX_GCODE_BYTES, WorkerError

_FIXTURE = Path(__file__).resolve().parent / "fixtures" / "tetrahedron.stl"
_FIXTURE_SHA256 = "f6f6c5c747e0b4a033b91a99fade31442e9f186113f04c41b80fe71221132618"


def qualify_cura_runtime(runtime_root, version, *, expected_receipt_sha256,
                         scratch_parent):
    """Run a fresh fixed fixture on precisely the source-bound runtime."""
    root = Path(runtime_root)
    scratch_parent = Path(scratch_parent)
    if (not scratch_parent.is_absolute() or scratch_parent.is_symlink()
            or not scratch_parent.is_dir()
            or scratch_parent.resolve().is_relative_to(root.resolve())):
        raise WorkerError("Unsafe Cura qualification scratch directory.")
    verify_cura_source_receipt(root, version,
                               expected_receipt_sha256=expected_receipt_sha256)
    if _FIXTURE.is_symlink() or not _FIXTURE.is_file() or _FIXTURE.stat().st_size > 4096:
        raise WorkerError("Missing Cura native qualification fixture.")
    fixture_bytes = _FIXTURE.read_bytes()
    if hashlib.sha256(fixture_bytes).hexdigest() != _FIXTURE_SHA256:
        raise WorkerError("Cura native qualification fixture digest mismatch.")
    with tempfile.TemporaryDirectory(prefix="cura-qualification-", dir=scratch_parent) as temp:
        workdir = Path(temp)
        (workdir / "input.stl").write_bytes(fixture_bytes)
        result = run_staged_acceptance(root, workdir, timeout_seconds=180)
        if (result.get("version") != version or result.get("status") != "completed"
                or result.get("candidate_only") is not True):
            raise WorkerError("Cura baseline native acceptance did not complete.")
        output = workdir / "output.gcode"
        tools = inspect_cura_gcode_tools(output)
        if (tools["deposition_moves"].get(0, 0) <= 0
                or set(tools["deposition_moves"]) != {0}):
            raise WorkerError("Cura baseline did not deposit with the expected tool.")
        with output.open("rb") as stream:
            raw = stream.read(MAX_GCODE_BYTES + 1)
        if len(raw) > MAX_GCODE_BYTES or len(raw) != result["bytes"]:
            raise WorkerError("Cura baseline G-code size mismatch.")
        report = {
            "schema_version": 1,
            "version": version,
            "source_receipt_sha256": expected_receipt_sha256,
            "fixture_sha256": _FIXTURE_SHA256,
            "gcode_sha256": hashlib.sha256(raw).hexdigest(),
            "gcode_bytes": len(raw),
            "deposition_moves": tools["deposition_moves"][0],
            "status": "baseline_qualified",
            "candidate_only": True,
        }
    # Detect a changed runtime during qualification, not just before launch.
    verify_cura_source_receipt(root, version,
                               expected_receipt_sha256=expected_receipt_sha256)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", required=True, type=Path)
    parser.add_argument("--version", required=True)
    parser.add_argument("--receipt-sha256", required=True)
    parser.add_argument("--scratch-parent", required=True, type=Path)
    args = parser.parse_args(argv)
    print(json.dumps(qualify_cura_runtime(
        args.runtime, args.version, expected_receipt_sha256=args.receipt_sha256,
        scratch_parent=args.scratch_parent,
    ), sort_keys=True))


if __name__ == "__main__":
    main()
