# Snapmaker Orca engine integration — development gate

Status: **foundation / draft PR; not yet executable or merge-ready**.

## Direction

Snapmaker Orca is its **own engine identity** (`snapmakerorca`) and keeps
Snapmaker's own exact native profiles, release identity and U1 toolhead
semantics. It uses the **existing MakerVault slicer UI**, server-side
editor/plate/thumbnail/material framework and shared Orca-family JSON
translators. Do not rebuild, patch, or independently reimplement the
Snapmaker slicing engine. Do not change working OrcaSlicer, Creality Print,
Bambu Studio or PrusaSlicer behaviour to make the fork fit.

The initial pinned upstream catalogue is
`Snapmaker/OrcaSlicer` release `v2.4.1`. The upstream release has a
Linux x86_64 AppImage, but its existence is **not** evidence of functioning
headless output, verified U1 toolchanges or safe printer submission.
The native official profile search/import already exists in MakerVault;
this PR connects its imported Snapmaker profiles to the shared secure
parent-chain resolver and starts connecting standard MakerVault controls.

## Implemented foundations

- **Profile provenance:** Same owner, same `snapmakerorca` engine,
  exact `2.4.1` version, same profile kind and exact source scope for
  each native `inherits` link; deterministic, bounded, cycle-safe merge.
  Neither an OrcaSlicer nor another vendor's same-named parent is allowed.
- **MakerVault control translation:** Reuse
  `slicer_native_overrides.apply_orca_job_overrides` for native build
  plate and single-material display colour; reuse
  `slicer_process_settings.apply_process_overrides` for native
  process values. Prepare ephemeral resolved JSON only; never mutate
  the user-imported native preset.
- **Slice preflight:** Existing authenticated profile integrity and
  native-process stages can resolve Snapmaker's own imported profiles.
  Unsupported native painting/modifier mappings fail explicitly instead
  of disappearing silently.
- **Existing model/preview architecture:** Retain existing shared plate,
  mesh thumbnail, layer preview and material-topology infrastructure;
  no duplicate editor or renderer.

## Native acceptance gates (unverified, do not unlock prematurely)

1. Pin the **exact official Linux AppImage SHA-256**, inspect its installed
   executable/runtime layout and derive a worker-only execution identity.
   The installer must use its current download validation, activation and
   rollback design, not user-supplied executables or dynamic URLs.
2. Reuse the current isolated `orca_runner` only where the Snapmaker fork's
   **real native CLI** accepts the same flags and produces a valid output.
   Verify an STL, then a 3MF from MakerVault with native Snapmaker printer,
   process and filament presets. Audit real G-code, bounds and extrusion.
3. Validate U1 **four independent printheads** using reported machine
   topology, source-native tool IDs, verified nozzle slots and explicit
   physical-slot-to-tool mappings. Never assume four is a global limit:
   other future printers can report their own topology. Do not confuse
   nozzle/tool IDs with filament spool locations.
4. Map the standard MakerVault operations through the existing engine
   adapters, with real fork-specific 3MF/G-code evidence for
   colour/support/seam/fuzzy painting, variable layers, modifiers and
   negative volumes, multi-model plates, toolchanges and prime tower.
   Reuse the shared preview/output/thumbnail and resource-budget paths.
5. Qualify desktop/mobile editor, profile search, save/download G-code and
   existing printer submission flows. **No physical U1 submission** without
   native toolchange/firmware and connection-adapter qualification.
6. Run all existing four-engine regression checks and Snapmaker-specific
   cases. A passing unit test does not replace a genuine pinned-binary
   acceptance run.

## Current boundaries

Snapmaker's profile catalogue is candidate-only. MakerVault's isolated
worker registry and installer do **not** currently offer a validated
`snapmakerorca` runtime. The new mapping code must not be described as
working slicing, U1 compatibility, physical print support or feature
parity until those gates pass.

The integration must inherit existing MakerVault features and
capability-driven controls, not fabricate a second slicer UI or rebuild
Snapmaker Orca source.

## Source-backed qualification findings (29 November 2026)

- Pin: the official `v2.4.1` Ubuntu 24.04 AppImage is
  `Snapmaker_Orca_Linux_AppImage_Ubuntu2404_V2.4.1.AppImage`
  (SHA-256 `2b5117e22d04a3a27bcdfc5a873c55d28ff3b7ce9721946de1f134fa97d2cc06`).
  The GitHub Actions probe downloaded and independently checked this digest.
- Source: `src/Snapmaker_Orca.cpp` implements the existing Orca CLI
  `load_settings`, `load_filaments`, `load_defaultfila`, `slice`,
  `mtcpp`, `mstpp` and `outputdir` options. Reuse the existing
  MakerVault Orca worker; do not rebuild the C++ slicer.
- Dependency differences: official Snapmaker AppRun requires OpenGL and
  WebKitGTK 4.1 host libraries on the acceptance runner. Both are explicitly
  installed by the test workflow and provided by the combined worker Dockerfile.
- Genuine native acceptance is **NOT PASSING**: with the dependencies
  installed, the pinned official AppRun accepts `--help`, but the U1
  single-STL fixture crashed (SIGSEGV, subprocess return `-11`)
  around `Initializing StaticPrintConfigs`. This is not G-code proof;
  the main installer deliberately does not offer Snapmaker activation.
  The failure cannot be fixed by inventing different output or assuming
  the main Orca 2.5.0 executable is an interchangeable Snapmaker engine.
- The official U1 0.4-nozzle child preset declares four nozzle diameters,
  overriding its `fdm_U1` parent's five defaults. MakerVault now derives
  tool counts from the **resolved selected native child**, so future
  profiles may have different tool counts.
- The Snapmaker source guidance identifies incompatible regular PETG versus
  `@U1` material presets. The mapping adapter checks the native
  `compatible_printers` list against the selected native machine name.
- Saved Snapmaker G-code, if produced during future offline qualification,
  is marked offline-only and rejected for **both upload and print**, without
  a supervised-print bypass.

### Investigation focus

Diagnose the *unmodified official* Snapmaker AppImage's SIGSEGV in the
isolated CLI environment before enabling the exact release. Compare an
AppRun invocation with AppImage extraction-and-run, runtime resource paths,
and official preset inheritance. Preserve all upstream files and machine
firmware behaviour. Once a genuine exact-version U1 single-model G-code
test succeeds, add separate real binary tests for multi-object and four
native tools, then enable the installer. Do not lower the gate to a
successful `--help` or non-G-code CLI operation.
