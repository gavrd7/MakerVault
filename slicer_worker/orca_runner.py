"""Candidate OrcaSlicer worker adapter; not an approved engine installation.

The CLI argument structure follows upstream Orca's documented --slice,
--load-settings, --load-filaments and --outputdir options. Each exact binary
version and produced G-code still needs independent real fixture validation.
"""
import json
import io
import zipfile
from xml.etree import ElementTree as ET
import os
import re
from pathlib import Path
import signal
import subprocess
import logging
import threading
from collections import deque

from .resource_budget import model_input_budget, gcode_output_budget
from .stl_validation import STL_CAPACITY_REASON, StlCapacityError, StlValidationError, validate_stl
from .three_mf_validation import validate_worker_3mf
from .headless_env import slicing_environment
from .anycubic_display_runtime import (
    anycubic_display_command, anycubic_display_environment,
)
from .runner import (
    DEFAULT_TIMEOUT_SECONDS, MAX_NATIVE_SLICE_TIMEOUT_SECONDS, MAX_GCODE_BYTES, MAX_MODEL_BYTES, MAX_PROFILE_BYTES,
    WorkerError, _regular_file, _output_path,
)


# Never execute post-processing commands from imported profiles.
SCRIPT_KEYS = {
    "post_process", "post_process_scripts", "post_processing", "post_processing_scripts",
}
# Official printer profiles can include print-host connection preferences.
# They have no purpose in offline G-code generation. Remove them only from
# the worker's scratch copy, not the saved upstream profile.
NETWORK_KEYS = {
    "print_host", "printhost_apikey", "printhost_password",
    "printhost_authorization_type", "printer_agent", "print_host_webui",
    "printhost_ssl_ignore_revoke",
}
FORBIDDEN_KEYS = SCRIPT_KEYS | NETWORK_KEYS

logger = logging.getLogger(__name__)

def _engine_exit_reason(stderr):
    """Classify diagnostics without exposing private file paths or profile data."""
    message = stderr.decode("utf-8", errors="replace").lower()
    if any(term in message for term in (
        "qt.qpa.plugin", "could not load the qt platform plugin",
        "could not connect to display", "no qt platform plugin",
    )):
        return "qt-platform-failed"
    if any(term in message for term in (
        "error while loading shared libraries", "cannot open shared object file",
        "library not found",
    )):
        return "missing-runtime-library"
    if any(term in message for term in (
        "appimage", "squashfs", "fuse", "failed to extract",
    )):
        return "appimage-runtime-failed"
    if any(term in message for term in (
        "unrecognized option", "unknown option", "invalid command line",
        "unrecognized argument",
    )):
        return "unsupported-cli-option"
    if "too small line width" in message:
        return "native-line-width-invalid"
    if any(term in message for term in (
        "param values in 3mf/config error", "not in range",
        "out of range", "config option value",
    )):
        return "native-project-settings-invalid"
    if any(term in message for term in (
        "failed to load 3mf", "invalid 3mf", "3mf import failed",
        "3mf load failed", "failed to load project",
    )):
        return "native-project-load-failed"
    if any(term in message for term in (
        "invalid config", "invalid configuration", "invalid preset",
        "invalid profile", "failed to load config", "failed to load settings",
        "failed to load preset", "configuration error",
    )):
        return "native-profile-load-failed"
    return "engine-exited"


# Orca emits a bounded set of option identifiers after its CLI settings
# validation heading. Never log values, arbitrary strings, paths or secrets.
_CONFIG_LINE = re.compile(r"^\s*([a-z][a-z0-9_]{1,63})\s*:\s*\S", re.I)
_SENSITIVE_WORDS = ("secret", "password", "token", "apikey", "api_key",
                    "authorization", "credential", "private", "access_key")


def _safe_out_of_range_options(output):
    """Only report syntactically safe setting identifiers in validation block."""
    message = output.decode("utf-8", errors="replace")[:32768]
    lines = message.splitlines()
    found = []
    in_block = False
    for line in lines:
        if "param values in 3mf/config error" in line.lower():
            in_block = True
            continue
        if not in_block:
            continue
        match = _CONFIG_LINE.match(line)
        if not match:
            if found:
                break
            continue
        key = match.group(1).lower()
        if not any(word in key for word in _SENSITIVE_WORDS) and key not in found:
            found.append(key)
        if len(found) >= 8:
            break
    return tuple(found)


def _bounded_stderr(stream, tail, limit=8192, head=None):
    """Drain a process stream retaining bounded first and final diagnostic bytes."""
    head_bytes = 0
    try:
        while chunk := stream.read(4096):
            if head is not None and head_bytes < limit:
                first = chunk[:limit - head_bytes]
                head.append(first)
                head_bytes += len(first)
            tail.append(chunk)
            total = sum(len(part) for part in tail)
            while total > limit and tail:
                first = tail.popleft()
                total -= len(first)
                if total < limit:
                    tail.appendleft(first[-(limit - total):])
                    break
    finally:
        stream.close()


def _native_json(path, *, native_family="orca"):
    try:
        text = path.read_text(encoding="utf-8-sig")
        value = json.loads(text)
    except (ValueError, OSError, UnicodeError):
        raise WorkerError("Invalid native Orca JSON profile.") from None
    if not isinstance(value, dict):
        raise WorkerError("Orca profile must be a JSON object.")
    # Orca system/user profiles commonly inherit missing machine and material
    # settings. A worker with only three staged files cannot safely resolve
    # external parents, so do not silently substitute defaults.
    if value.get("inherits"):
        raise WorkerError("Orca profile requires an unbundled parent preset; use a verified complete native profile bundle.")
    sanitized = False
    def check(node, depth=0):
        nonlocal sanitized
        if depth > 12:
            raise WorkerError("Native Orca profile nesting exceeds its limit.")
        if isinstance(node, dict):
            for key in list(node):
                normalized = str(key).strip().lower()
                if normalized in SCRIPT_KEYS:
                    # Anycubic's bundled presets can declare an *empty*
                    # post-process field. Remove only an empty declaration
                    # from the private worker scratch copy; never execute or
                    # permit a nonempty script, command or callable.
                    if (native_family == "anycubic" and
                            (node[key] is None or node[key] == "" or
                             node[key] == [])):
                        del node[key]
                        sanitized = True
                        continue
                    raise WorkerError("Unsafe Orca profile command or network setting.")
                if normalized in NETWORK_KEYS:
                    del node[key]
                    sanitized = True
                    continue
                check(node[key], depth + 1)
        elif isinstance(node, list):
            if len(node) > 4096:
                raise WorkerError("Native Orca profile contains too many entries.")
            for item in node:
                check(item, depth + 1)
    check(value)
    if sanitized:
        # The source exists only in an isolated ephemeral worker directory.
        # Never alter MakerVault's original encrypted profile.
        path.write_text(json.dumps(value, ensure_ascii=False, separators=(",", ":")),
                        encoding="utf-8")


def _execution_binary(binary: Path):
    """Use the extracted, image-pinned AppRun instead of AppImage/FUSE.

    The registry verifies the unchanged official AppImage SHA-256. Its extracted
    AppDir is baked into the same immutable Docker image at build time. Never
    execute an AppImage from the per-job scratch directory or extract one during
    a request.
    """
    if binary.suffix.lower() != ".appimage":
        return binary
    appdir = binary.parent / "squashfs-root"
    entry = appdir / "AppRun"
    if appdir.is_symlink() or not appdir.is_dir() or not entry.exists():
        raise WorkerError("Pinned OrcaSlicer AppImage has no extracted runtime.")
    resolved_dir = appdir.resolve(strict=True)
    resolved_entry = entry.resolve(strict=True)
    if (not resolved_entry.is_relative_to(resolved_dir)
            or not resolved_entry.is_file() or not os.access(resolved_entry, os.X_OK)):
        raise WorkerError("Pinned OrcaSlicer extracted runtime is unsafe or unavailable.")
    return entry


def orca_command(binary: Path, workdir: Path, *,
                 experimental_all_plates=False, experimental_no_arrange=False,
                 native_family="orca", anycubic_project_version=None, anycubic_semantic_research=False, anycubic_region_seam_research=False, anycubic_flush_matrix_research=False, anycubic_modifier_colour_research=False,
                 anycubic_painted_negative_probe=False):
    """Fixed slicing command; experimental flags are for isolated probes only."""
    if anycubic_region_seam_research and (native_family != "anycubic" or anycubic_project_version is None or not (workdir / "native-modifier-project.marker").is_file() or anycubic_semantic_research):
        raise WorkerError("Invalid Anycubic region seam research request.")
    flush_marker = workdir / "anycubic-flush-matrix-research.marker"
    if anycubic_flush_matrix_research:
        if (native_family != "anycubic" or anycubic_project_version is None
                or flush_marker.is_symlink() or not flush_marker.is_file()
                or flush_marker.read_bytes() != b"v1"
                or (workdir / "native-modifier-project.marker").exists()):
            raise WorkerError("Invalid isolated Anycubic flush matrix research request.")
    elif flush_marker.exists() or flush_marker.is_symlink():
        raise WorkerError("Unexpected Anycubic native flush research marker.")
    if anycubic_semantic_research and (native_family != "anycubic" or anycubic_project_version is None):
        raise WorkerError("Invalid Anycubic semantic research request.")
    modifier_colour_marker = workdir / "anycubic-modifier-colour-research.marker"
    if anycubic_modifier_colour_research:
        if (native_family != "anycubic" or anycubic_project_version is None
                or anycubic_semantic_research or anycubic_region_seam_research
                or anycubic_flush_matrix_research or modifier_colour_marker.is_symlink()
                or not modifier_colour_marker.is_file()
                or modifier_colour_marker.read_bytes() != b"v1"
                or not (workdir / "native-modifier-project.marker").is_file()):
            raise WorkerError("Invalid isolated Anycubic modifier-colour research request.")
    elif modifier_colour_marker.exists() or modifier_colour_marker.is_symlink():
        raise WorkerError("Unexpected Anycubic modifier-colour research marker.")
    if type(anycubic_painted_negative_probe) is not bool:
        raise WorkerError("Invalid Anycubic negative-paint diagnostic flag.")
    negative_marker = workdir / "anycubic-painted-negative-probe.marker"
    if anycubic_painted_negative_probe:
        if (native_family != "anycubic" or anycubic_project_version is None
                or not anycubic_modifier_colour_research
                or negative_marker.is_symlink()
                or not negative_marker.is_file()
                or negative_marker.read_bytes() != b"probe-v1"):
            raise WorkerError("Invalid isolated Anycubic negative-paint CLI diagnostic.")
    elif negative_marker.exists() or negative_marker.is_symlink():
        raise WorkerError("Unexpected Anycubic negative-paint diagnostic marker.")
    if native_family not in ("orca", "anycubic"):
        raise WorkerError("Unrecognized native slicer command family.")
    if binary.is_symlink() or not binary.is_file() or not os.access(binary, os.X_OK):
        raise WorkerError("Approved OrcaSlicer binary is unavailable.")
    if (not isinstance(experimental_all_plates, bool) or
            not isinstance(experimental_no_arrange, bool)):
        raise WorkerError("Invalid isolated slicer probe options.")
    is_project = (workdir / "input.3mf").exists()
    from .independent_plate import object_count
    independent_count = object_count(workdir)
    if independent_count is not None and not is_project:
        raise WorkerError("Independent models require a native 3MF.")
    if (experimental_all_plates or experimental_no_arrange) and not is_project:
        raise WorkerError("Experimental plate mode requires a 3MF input.")
    streamed_marker = workdir / "orca-streamed-plate.marker"
    if streamed_marker.is_symlink():
        raise WorkerError("Invalid streamed Orca marker.")
    streamed = streamed_marker.exists()
    if streamed and (not is_project or not streamed_marker.is_file()
                     or streamed_marker.read_bytes() != b"v1"):
        raise WorkerError("Invalid streamed Orca project marker.")
    if streamed:
        from .streamed_orca_validation import streamed_orca_memory_budget
        maximum = streamed_orca_memory_budget() // 8
    else:
        maximum = model_input_budget()
    model = _regular_file(workdir, "input.3mf" if is_project else "input.stl", maximum)
    painted_marker = workdir / "snapmaker-painted-project.marker"
    if painted_marker.is_symlink() or (painted_marker.exists() and
            (not painted_marker.is_file() or painted_marker.read_bytes() != b"v1")):
        raise WorkerError("Invalid native Snapmaker painted project marker.")
    native_painted = painted_marker.exists()
    if native_painted and (not is_project or streamed or
                           (workdir / "native-modifier-project.marker").exists()):
        raise WorkerError("Snapmaker native painting requires isolated 3MF palette.")
    # Research-only Elegoo single-material multi-object support fixture.
    # The public worker API has no field which creates this marker: only the
    # offline native acceptance probe writes it to an isolated scratch dir.
    elegoo_multi_support_marker = workdir / "elegoo-multi-support-research.marker"
    if (elegoo_multi_support_marker.is_symlink() or
            (elegoo_multi_support_marker.exists() and
             (not is_project or streamed or native_painted or
              not elegoo_multi_support_marker.is_file() or
              elegoo_multi_support_marker.read_bytes() != b"v1"))):
        raise WorkerError("Invalid Elegoo isolated multi-support research marker.")
    elegoo_multi_support = elegoo_multi_support_marker.exists()
    if elegoo_multi_support and (
            (workdir / "snapmaker-runtime.marker").exists() or
            (workdir / "native-modifier-project.marker").exists() or
            (workdir / "elegoo-colour-support-research.marker").exists()):
        raise WorkerError("Conflicting native Elegoo multi-support research modes.")
    multi_semantic_marker = workdir / "elegoo-multi-semantic.marker"
    if (multi_semantic_marker.is_symlink() or
            (multi_semantic_marker.exists() and (
                not is_project or streamed or native_painted or elegoo_multi_support
                or (workdir / "snapmaker-runtime.marker").exists()
                or (workdir / "native-modifier-project.marker").exists()
                or not multi_semantic_marker.is_file()
                or multi_semantic_marker.read_bytes() != b"v1"))):
        raise WorkerError("Invalid isolated Elegoo multi-semantic marker.")
    elegoo_multi_semantic = multi_semantic_marker.exists()
    elegoo_seam_marker = workdir / "elegoo-seam-modifier.marker"
    if elegoo_seam_marker.is_symlink() or (elegoo_seam_marker.exists() and (
            not is_project or streamed or native_painted or elegoo_multi_support
            or not (workdir / "native-modifier-project.marker").is_file()
            or not elegoo_seam_marker.is_file()
            or elegoo_seam_marker.read_bytes() != b"v1")):
        raise WorkerError("Invalid isolated Elegoo seam/positive-modifier marker.")
    elegoo_seam_modifier = elegoo_seam_marker.exists()
    elegoo_negative_marker = workdir / "elegoo-seam-negative.marker"
    if elegoo_negative_marker.is_symlink() or (elegoo_negative_marker.exists() and (
            not is_project or streamed or native_painted or elegoo_multi_support
            or elegoo_seam_modifier
            or not (workdir / "native-modifier-project.marker").is_file()
            or not elegoo_negative_marker.is_file()
            or elegoo_negative_marker.read_bytes() != b"v1")):
        raise WorkerError("Invalid isolated Elegoo seam/negative-volume marker.")
    elegoo_seam_negative = elegoo_negative_marker.exists()
    elegoo_colour_layers_marker = workdir / "elegoo-colour-layers.marker"
    if elegoo_colour_layers_marker.is_symlink() or (
            elegoo_colour_layers_marker.exists() and (
                not is_project or streamed or native_painted or elegoo_multi_support
                or elegoo_seam_modifier or elegoo_seam_negative or
                (workdir / "native-modifier-project.marker").exists()
                or not elegoo_colour_layers_marker.is_file()
                or elegoo_colour_layers_marker.read_bytes() != b"v1")):
        raise WorkerError("Invalid isolated Elegoo colour-layer marker.")
    native_object_settings = False
    streamed_triangles = None
    if not is_project:
        try:
            validate_stl(model.read_bytes())
        except StlCapacityError as exc:
            raise WorkerError(STL_CAPACITY_REASON) from exc
        except StlValidationError as exc:
            raise WorkerError("Input STL failed structural validation.") from exc
    profiles = [
        _regular_file(workdir, name, MAX_PROFILE_BYTES)
        for name in ("printer.json", "filament.json", "process.json")
    ]
    for item in profiles:
        _native_json(item, native_family=native_family)
    # The worker writes an explicit ordered palette only for the bounded
    # multi-filament protocol. No globbing, arbitrary paths or user arguments.
    palette = []
    for index in range(16):
        path = workdir / ("filament-" + str(index) + ".json")
        if not path.exists():
            if any((workdir / ("filament-" + str(j) + ".json")).exists()
                   for j in range(index + 1, 16)):
                raise WorkerError("Non-contiguous native filament palette.")
            break
        profile = _regular_file(workdir, path.name, MAX_PROFILE_BYTES)
        _native_json(profile, native_family=native_family)
        palette.append(profile)
    if palette and (not is_project or len(palette) < 2 or
                    profiles[1].read_bytes() != palette[0].read_bytes()):
        raise WorkerError("Multi-filament palette does not match the native 3MF job.")
    if elegoo_colour_layers_marker.exists():
        if len(palette) not in (2, 4):
            raise WorkerError("Invalid Elegoo colour-layer palette.")
        if len(palette) == 4 and str(json.loads(profiles[2].read_bytes()).get("enable_prime_tower")) != "0":
            raise WorkerError("Elegoo four-colour variable layers require a disabled prime tower.")
    if is_project:
        model_bytes = model.read_bytes()
        # Validate the archive once, against the actual request topology.
        # Without a palette, extruder metadata must remain forbidden.
        native_modifiers = (workdir / "native-modifier-project.marker").exists()
        if native_modifiers and palette and not anycubic_modifier_colour_research:
            raise WorkerError("Modifier jobs cannot include an unverified multi-tool palette.")
        if anycubic_modifier_colour_research and len(palette) != 2:
            raise WorkerError("Anycubic modifier-colour research requires exactly two materials.")
        if native_painted:
            if not 2 <= len(palette) <= 4:
                raise WorkerError("Snapmaker painted project needs two to four native tools.")
            from .snapmaker_component_validation import validate_snapmaker_painted_components
            validate_snapmaker_painted_components(
                model_bytes, printer=profiles[0].read_bytes(),
                process=profiles[2].read_bytes(),
                filaments=[path.read_bytes() for path in palette])
        if streamed:
            if native_modifiers or palette:
                raise WorkerError("Streamed Orca plates cannot contain native object controls.")
            from .streamed_orca_validation import validate_streamed_orca_3mf
            streamed_triangles = validate_streamed_orca_3mf(model_bytes)["triangles"]
        elif not native_painted:
            if anycubic_modifier_colour_research:
                from .modifier_3mf_validation import validate_modifier_fixture_3mf
                validate_modifier_fixture_3mf(
                    model_bytes, allow_base_colour=True,
                    allow_painted_negative_probe=anycubic_painted_negative_probe)
            else:
                validate_worker_3mf(model_bytes,
                                native_tool_count=len(palette) if palette else None,
                                allow_native_modifier_fixture=native_modifiers,
                                allow_anycubic_semantics=anycubic_semantic_research,
                                independent_objects=independent_count,
                                snapmaker_single_material=not palette and (
                                    anycubic_region_seam_research or
                                    (workdir / "snapmaker-runtime.marker").is_file()
                                    or elegoo_multi_support or elegoo_multi_semantic
                                    or elegoo_seam_modifier or elegoo_seam_negative
                                    ),
                                allow_snapmaker_semantics=bool(palette) and (workdir / "snapmaker-runtime.marker").is_file(),
                                allow_elegoo_colour_layer_ranges=len(palette) in (2, 4) and
                                    elegoo_colour_layers_marker.is_file(),
                                allow_elegoo_research_colour_support=bool(palette) and (
                                    workdir / "elegoo-colour-support-research.marker").is_file(),
                                allow_elegoo_research_fuzzy_object=not palette and (
                                    workdir / "elegoo-fuzzy-object-research.marker").is_file(),
                                elegoo_research_colour_semantic=(
                                    "paint_seam" if palette and
                                    (workdir / "elegoo-colour-seam-research.marker").is_file()
                                    else "paint_fuzzy_skin" if palette and
                                    (workdir / "elegoo-colour-fuzzy-research.marker").is_file()
                                    else None))
        if elegoo_multi_semantic:
            if palette or native_modifiers:
                raise WorkerError("Elegoo grouped painting requires a single native material.")
            from .elegoo_multi_semantic_validation import validate_elegoo_multi_semantic_3mf
            validate_elegoo_multi_semantic_3mf(model_bytes)
        if elegoo_multi_support:
            if palette or native_modifiers or not is_project:
                raise WorkerError("Elegoo multi-support research requires a single native material.")
            from .elegoo_multi_support_research import validate_elegoo_multi_support_research
            validate_elegoo_multi_support_research(model_bytes)
        # Inspect the manifest only after all archive bounds have been checked.
        with zipfile.ZipFile(io.BytesIO(model_bytes)) as archive:
            if "Metadata/model_settings.config" in archive.namelist():
                metadata = ET.fromstring(archive.read("Metadata/model_settings.config"))
                native_object_settings = bool(metadata.findall("object"))
    # Convert only the already validated common project, never a supplied
    # vendor archive. The explicit version is currently used by offline
    # qualification; service admission remains independently gated.
    native_process_path = profiles[2]
    if anycubic_project_version is not None:
        if (native_family != "anycubic" or not is_project or streamed or native_painted
                or (native_modifiers and anycubic_semantic_research)
                or (native_modifiers and palette and not anycubic_modifier_colour_research)):
            raise WorkerError("Invalid Anycubic native project conversion request.")
        from .anycubic_native_project import (
            pack_anycubic_project, expanded_tool_process, expanded_tool_filaments)
        printer_doc = json.loads(profiles[0].read_bytes())
        process_doc = json.loads(profiles[2].read_bytes())
        filament_docs = [json.loads(path.read_bytes()) for path in (palette or [profiles[1]])]
        if len(palette) > 4:
            if native_modifiers or anycubic_semantic_research or anycubic_flush_matrix_research:
                raise WorkerError("Expanded Anycubic tools require plain native projects.")
            from .anycubic_native_feature_admission import validate_expanded_plain_project
            validate_expanded_plain_project(model_bytes)
            process_doc = expanded_tool_process(printer_doc, process_doc, len(palette))
            native_process_path = workdir / "anycubic-expanded-process.json"
            with native_process_path.open("xb") as stream:
                stream.write(json.dumps(process_doc, separators=(",", ":")).encode())
            filament_docs = expanded_tool_filaments(filament_docs)
            palette = []
            for index, doc in enumerate(filament_docs):
                path = workdir / f"anycubic-expanded-filament-{index}.json"
                with path.open("xb") as stream:
                    stream.write(json.dumps(doc, separators=(",", ":")).encode())
                palette.append(path)
        converted = pack_anycubic_project(
            model_bytes, printer_doc, process_doc,
            filament_docs,
            version=anycubic_project_version, semantic_research=anycubic_semantic_research,
            modifier_research=native_modifiers,
            region_seam_research=anycubic_region_seam_research,
            flush_matrix_research=anycubic_flush_matrix_research,
            modifier_colour_research=anycubic_modifier_colour_research,
            painted_negative_probe=anycubic_painted_negative_probe,
            **({"independent_objects": independent_count} if independent_count is not None else {}))
        model = workdir / "anycubic-native.3mf"
        # Exclusive creation prevents following pre-existing links or replacing
        # files. The original validated input remains intact.
        with model.open("xb") as stream:
            stream.write(converted)
        native_object_settings = True
    outdir = workdir / "orca-output"
    if outdir.exists() or outdir.is_symlink():
        raise WorkerError("Output directory is not empty; fresh scratch is required.")
    _output_path(workdir)
    executable = _execution_binary(binary)
    return [
        str(executable), str(model), "--load-settings",
        str(native_process_path) + ";" + str(profiles[0]),
        "--load-filaments", ";".join(str(path) for path in palette) if palette else str(profiles[1]),
        # Anycubic's --load-filament-ids is one entry PER INPUT FILE,
        # not per material. A 3MF is one input even when it contains
        # several native object extruders; 4 IDs here causes CLI exit 254.
        # Keep the native one-plate flag while relying on 3MF object maps.
        *(["--allow-multicolor-oneplate"] if native_family == "anycubic" and palette else []),
        *([] if native_family == "anycubic" else ["--load-defaultfila"]),
        *(["--arrange", "1"] if not is_project else
          ["--arrange", "0"] if native_object_settings or experimental_no_arrange
          or independent_count is not None else []),
        "--slice", "0" if (experimental_all_plates or native_family == "anycubic") else "1",
        *(["--ensure-on-bed"] if native_family == "anycubic" else []),
        "--mtcpp", str(max(500000, streamed_triangles or 0)), "--mstpp", "300",
        "--outputdir", str(outdir),
    ]


def run_orca(binary: Path, workdir: Path, *, timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
             experimental_all_plates=False, experimental_no_arrange=False,
             native_family="orca", anycubic_project_version=None, anycubic_semantic_research=False, anycubic_region_seam_research=False, anycubic_flush_matrix_research=False, anycubic_modifier_colour_research=False,
                 anycubic_painted_negative_probe=False, native_progress=False):
    """Run the proposed Orca integration inside an already isolated worker."""
    if type(timeout_seconds) is not int or not 1 <= timeout_seconds <= MAX_NATIVE_SLICE_TIMEOUT_SECONDS:
        raise WorkerError("Invalid slice timeout.")
    workdir = Path(workdir).resolve(strict=True)
    if not workdir.is_dir():
        raise WorkerError("Worker scratch directory is invalid.")
    command = orca_command(Path(binary), workdir,
                           experimental_all_plates=experimental_all_plates,
                           experimental_no_arrange=experimental_no_arrange,
                           native_family=native_family,
                           anycubic_project_version=anycubic_project_version,
                           anycubic_semantic_research=anycubic_semantic_research,
                           anycubic_region_seam_research=anycubic_region_seam_research,
                           anycubic_flush_matrix_research=anycubic_flush_matrix_research,
                           anycubic_modifier_colour_research=anycubic_modifier_colour_research,
                           anycubic_painted_negative_probe=anycubic_painted_negative_probe)
    if native_progress and native_family == "orca":
        from .native_progress import _FIFO_NAME
        # Server-built fixed path, never derived from a client value.
        command[1:1] = ["--pipe", str(workdir / _FIFO_NAME)]
    environment = slicing_environment(workdir)
    if native_family == "anycubic":
        # Official native Linux acceptance uses a real virtual X display.
        # Keep it isolated per slice instead of inheriting host DISPLAY or
        # relying on a different offscreen Qt plugin in production.
        command = anycubic_display_command(command, workdir=workdir)
        environment = anycubic_display_environment(environment)
    try:
        proc = subprocess.Popen(
            command, cwd=str(workdir),
            env=environment,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True,
        )
        # Orca can report CLI/config failures to stdout rather than stderr.
        # Drain *both* streams with bounded tails to avoid pipe deadlocks.
        # Never log or return raw content; only whitelisted reason categories.
        stderr_tail, stdout_tail = deque(), deque()
        stderr_head, stdout_head = deque(), deque()
        readers = []
        for name, tail, head in (("stderr", stderr_tail, stderr_head),
                                 ("stdout", stdout_tail, stdout_head)):
            stream = getattr(proc, name, None)
            if stream is not None:
                reader = threading.Thread(target=_bounded_stderr, args=(stream, tail, 8192, head), daemon=True)
                reader.start()
                readers.append(reader)
        try:
            proc.communicate(timeout=timeout_seconds) if not readers else proc.wait(timeout=timeout_seconds)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
            for reader in readers:
                reader.join(timeout=2)
            raise WorkerError("Slicing timed out.") from None
        for reader in readers:
            reader.join(timeout=2)
        if proc.returncode != 0:
            output = (b"".join(stderr_head) + b"\n" + b"".join(stderr_tail) +
                      b"\n" + b"".join(stdout_head) + b"\n" + b"".join(stdout_tail))
            reason = _engine_exit_reason(output)
            keys = ()
            if reason == "native-project-settings-invalid":
                keys = _safe_out_of_range_options(output)
                logger.warning("OrcaSlicer rejected native config ranges; known keys=%s; "
                               "unrecognised keys omitted", ",".join(keys) if keys else "none")
            # Orca's CLI uses 238 for some project/config validation exits.
            # Preserve this as a diagnostic class, not a claim about the cause.
            if native_family == "anycubic" and proc.returncode in (-signal.SIGSEGV, 128 + signal.SIGSEGV):
                reason = "native-process-segfault"
            elif reason == "engine-exited" and proc.returncode == 205:
                # Exit 205 can be a Print::validate rejection. Never infer
                # the specific setting unless the captured output names it.
                reason = "cli-print-validation-exit-205"
            elif reason == "engine-exited" and proc.returncode == 238:
                reason = "cli-validation-exit-238"
            elif reason == "engine-exited" and proc.returncode == 239:
                # Preserve the CLI status without assuming the precise cause:
                # version-dependent native preset compatibility is one source.
                reason = "cli-validation-exit-239"
            # Reason and exit status are bounded diagnostics, not CLI output.
            logger.warning("OrcaSlicer subprocess ended: exit=%s category=%s", proc.returncode, reason)
            error = WorkerError("OrcaSlicer CLI exited: " + reason + ".")
            # Expose only validated option identifiers, never CLI output or values.
            error.option_keys = keys if reason == "native-project-settings-invalid" else ()
            raise error
        outdir = workdir / "orca-output"
        if outdir.is_symlink() or not outdir.is_dir():
            raise WorkerError("OrcaSlicer produced no safe output directory.")
        outputs = list(outdir.iterdir())
        # Official Orca CLI releases can emit result.json or statistics next
        # to plate_1.gcode. They are metadata, not a second sliced plate.
        # Keep strict rejection of unknown, nested or linked artifacts.
        gcode = [p for p in outputs if p.suffix.lower() == ".gcode"]
        allowed_metadata = {"result.json"}
        if native_family == "anycubic" and len(gcode) == 1:
            # The genuine Anycubic 2.0.0.7 CLI produces a companion
            # plate_1.gcode.metadata next to the single G-code and
            # result.json. Do not read, upload or execute it. The companion
            # must match the exact generated plate, stay bounded and be a
            # regular file. This exception must never relax Orca's contract.
            metadata = gcode[0].name + ".metadata"
            if re.fullmatch(r"plate_[0-9]{1,3}\.gcode\.metadata", metadata):
                allowed_metadata.add(metadata)
        if (len(gcode) != 1 or len(outputs) > 4 or
                any(p.is_symlink() or not p.is_file() or
                    (p.name not in allowed_metadata and
                     p.suffix.lower() != ".gcode" and
                     not p.name.endswith(".statistics.json")) or
                    (p.name in allowed_metadata and p.stat().st_size > 1024 * 1024)
                    for p in outputs)):
            raise WorkerError("OrcaSlicer must produce exactly one G-code plate and only expected metadata.")
        source = gcode[0]
        if source.is_symlink() or not source.is_file() or not 0 < source.stat().st_size <= gcode_output_budget():
            raise WorkerError("OrcaSlicer output is missing or exceeds its limit.")
        target = _output_path(workdir)
        with source.open("rb") as src, target.open("xb") as dst:
            while chunk := src.read(65536):
                dst.write(chunk)
                if dst.tell() > gcode_output_budget():
                    raise WorkerError("G-code exceeded size limit.")
        with target.open("rb") as stream:
            if b"\x00" in stream.read(4096):
                raise WorkerError("OrcaSlicer produced unsupported binary G-code.")
        return {"status": "completed", "gcode_path": str(target), "bytes": target.stat().st_size}
    except OSError as exc:
        raise WorkerError("Isolated worker could not run OrcaSlicer.") from exc
