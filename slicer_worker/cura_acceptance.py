"""Explicit operator-only staging CuraEngine acceptance.

Example (inside a sandboxed test worker with manually validated installation):
  python3 -m slicer_worker.cura_acceptance --runtime /opt/cura-staging/5.14.0 \
      --scratch /tmp/curatest-job

The scratch directory must contain input.stl and no output.gcode. The runtime
must have a trusted, installer-generated manifest and a validated executable.
This entrypoint is NOT linked to MakerVault's HTTP worker or printer submission.
"""
import argparse
import json
from pathlib import Path

from .cura_runtime_manifest import read_staged_cura_runtime
from .cura_runner import run_cura_offline


def run_staged_acceptance(runtime_root, scratch_root, *, machine_id=None,
                          layer_height=0.2, timeout_seconds=300):
    runtime = read_staged_cura_runtime(Path(runtime_root), machine_id=machine_id)
    result = run_cura_offline(
        runtime.binary,
        Path(scratch_root),
        runtime.resources,
        definition=runtime.machine_id + ".def.json",
        definition_sha256=runtime.definition_sha256,
        parent_hashes=runtime.parent_hashes,
        binary_sha256=runtime.binary_sha256,
        loader_mode=runtime.loader_mode,
        library_hashes=runtime.library_hashes,
        settings={"layer_height": layer_height, "machine_extruder_count": 1},
        timeout_seconds=timeout_seconds,
    )
    # Report the staging slice and version, never grant production capability.
    return {
        "version": runtime.version,
        "status": result["status"],
        "bytes": result["bytes"],
        "audit": result["audit"],
        "candidate_only": True,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run a pinned staging CuraEngine slice")
    parser.add_argument("--runtime", required=True, type=Path)
    parser.add_argument("--scratch", required=True, type=Path)
    parser.add_argument("--machine", help="Existing installer-pinned machine manifest ID")
    parser.add_argument("--layer-height", default=0.2, type=float)
    parser.add_argument("--timeout", default=300, type=int)
    arguments = parser.parse_args(argv)
    result = run_staged_acceptance(
        arguments.runtime, arguments.scratch,
        machine_id=arguments.machine,
        layer_height=arguments.layer_height,
        timeout_seconds=arguments.timeout,
    )
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
