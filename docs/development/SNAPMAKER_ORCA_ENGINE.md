# Snapmaker Orca engine integration — development gate

Status: **native single-model CLI + existing-worker qualification passed; draft PR remains incomplete**.

## Direction

Snapmaker Orca is its **own engine identity** (`snapmakerorca`) and keeps
Snapmaker's own exact native profiles, release identity and U1 toolhead
semantics. It uses the **existing MakerVault slicer UI**, server-side
editor/plate/thumbnail/material framework and shared Orca-family JSON
translators. Do not rebuild, patch, or independently reimplement the
Snapmaker slicing engine. Do not change working OrcaSlicer, Creality Print,
Bambu Studio or PrusaSlicer behaviour to make the fork fit.

The initial pinned upstream catalogue is
`Snapmaker/OrcaSlicer` release `v2.4.1`. The upstream release has a Linux x86_64 AppImage. A real U1 native
single-model headless slice and existing Orca worker route now pass; this
is **not** evidence of verified U1 multi-tool changes or printer submission.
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
`snapmakerorca` runtime. The standard single-model native CLI and worker paths have passing
evidence; physical U1 printing, multi-toolhead changeovers, and full
MakerVault feature parity remain separately unverified.

The integration must inherit existing MakerVault features and
capability-driven controls, not fabricate a second slicer UI or rebuild
Snapmaker Orca source.

## Source-backed qualification and resolved blocker (29 November 2026)

- Pinned official Ubuntu 24.04 v2.4.1 AppImage:
  `Snapmaker_Orca_Linux_AppImage_Ubuntu2404_V2.4.1.AppImage`,
  SHA-256 `2b5117e22d04a3a27bcdfc5a873c55d28ff3b7ce9721946de1f134fa97d2cc06`.
- Extracted AppRun initially exited with SIGSEGV (-11) using the **unmodified official** Snapmaker U1 (0.4 nozzle) machine, 0.20 mm Standard process, Snapmaker PLA Basic filament and tetrahedron STL.
- GDB backtrace located the SIGSEGV in
  `Slic3r::DynamicPrintConfig::normalize_fdm(int)`, called from
  `Slic3r::CLI::run`'s per-preset load lambda.
  Upstream `src/libslic3r/PrintConfig.cpp` (v2.4.1, lines 7892–7897)
  dereferences `nozzle_diameter` whenever `wipe_tower_filament` exists,
  without testing for a missing nozzle field. The official U1 *process*
  preset contains the wipe-tower key; the nozzle vector is held in its
  selected *printer* preset. Loading and normalizing the process independently
  before merging machine settings triggers the null dereference.
- **Resolved without rebuilding upstream:** A Snapmaker-only adapter uses
  the exact resolved printer nozzle vector to enrich an **ephemeral CLI process
  copy** only when the wipe-tower key requires it. Imported and stored native
  profiles remain untouched; the real U1 four-head configuration is preserved.
  The adapter rejects missing/invalid nozzle topology rather than guessing.
- **True official native slice passed:** GitHub Actions downloaded and
  SHA-256 verified the official binary and generated 103,099-byte real
  extrusion G-code from the U1 STL and official U1 profiles.
- **Actual MakerVault worker route passed:** The same pinned official fork
  produced 101,977-byte extrusion G-code using the existing
  `slicer_worker.orca_runner.run_orca` implementation, without a second
  slicing engine or rebuilding the C++ code.
- Installer catalogue now admits exactly the pinned v2.4.1 release.
  This is *runtime installation approval*, not approval for physical
  upload or print. Experimental native fork output remains offline-only,
  enforced independently in printer submission.
- Source guidance documents that generic Snapmaker PETG is not necessarily
  compatible with U1 `@U1` filament profiles; the adapter validates
  exact native `compatible_printers` for imported filaments and processes.
- Snapmaker U1 0.4-mm child machine profile provides four nozzle diameters
  (parent defaults may have five). Tool counts are read dynamically from
  the selected resolved child rather than hard-coded.

### Remaining work

Real 3MF, multi-object U1 plates, independent toolhead mapping, native paint,
support/seam/fuzzy painting, variable layer heights, modifiers, prime tower,
cross-engine and full desktop/mobile acceptance are **not** qualified by a
single-model slice. Keep physical printer submission blocked until verified
U1 firmware/toolchange semantics and relevant existing MakerVault adapter
integration have passed tests.
