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
