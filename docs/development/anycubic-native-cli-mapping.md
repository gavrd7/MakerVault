# Anycubic Slicer Next: MakerVault native CLI and feature mapping

This is the implementation contract for the Anycubic Slicer Next engine, not
a list of planned generic UI features. The integration **does not fork or
reimplement the slicer**. It passes validated MakerVault geometry, feature
annotations and selected official printer/process/filament profiles to the
original Anycubic CLI.

## Reviewed upstream sources

- `ANYCUBIC-3D/AnycubicSlicerNext/src/OrcaSlicer.cpp`: native CLI
  `load_filaments`, `allow_multicolor_oneplate`, `load_filament_ids`,
  `mtcpp`, `mstpp`, and `flush_volumes_matrix` handling.
- `ANYCUBIC-3D/AnycubicSlicerNext/src/libslic3r/PrintConfig.cpp`: native
  `enable_support`, `support_type` (`normal(manual)`/
  `normal(auto)`), `seam_position` (`random`),
  `fuzzy_skin` (`none` when painted facets supply the texture),
  `fuzzy_skin_point_distance`, `fuzzy_skin_thickness`,
  `wipe_tower_x`, `wipe_tower_y`, `flush_volumes_matrix`,
  `flush_multiplier`.
- The shared MakerVault `slicer_worker/orca_runner.py` builds the fixed CLI
  command; `anycubic_native_project.py` constructs the validated
  vendor-compatible component 3MF; `backend/core/slicer_execution.py`
  selects the verified job/profile/plate controls. This mapping is shared
  across the desktop/mobile workbench.

## Native feature mappings

| MakerVault control | Native Anycubic mechanism | Admission and verification |
| --- | --- | --- |
| Single-model slicing | `--load-settings`, `--load-filaments`, `--slice 0`, `--ensure-on-bed`, private Xvfb | Genuine positive-E moving XY extrusion required; exact launcher and original ELF SHA |
| Printer, filament, plate, process presets | Imported native JSON + `--load-settings` and `--load-filaments` | Same MakerVault profile compatibility, temperature and bed preparation used for Orca-family engines |
| Two–four virtual materials | Ordered `filament-N.json` profiles, `--allow-multicolor-oneplate`, native 3MF per-object extruder settings | Logical T0–T3 model-local G-code audit; no claim that a logical tool equals an ACE feeder bay |
| Colour painting | `paint_color` triangle annotations in common MakerVault 3MF, converted into native external component meshes | Original source facets, ordered material colours and source-local extrusion; source mask precision needs native acceptance |
| Support painting | `paint_supports` facets, native `enable_support=1`; `normal(manual)` for enforcers, `normal(auto)` with blockers | Qualified one-model native 3MF route; worker independently verifies settings against facet state |
| Seam painting | `paint_seam` facets, native `seam_position=random` | Same shared Orca-family mapper; worker refuses masks with an unqualified process mode; precise seam blocker fidelity remains an effect-specific check |
| Selective fuzzy skin | `paint_fuzzy_skin` facets, native `fuzzy_skin=none`, `fuzzy_skin_point_distance=0.5`, `fuzzy_skin_thickness=0.25` | Painted-only native process mode, never global fuzzy on every wall; regional effect still requires native G-code evidence |
| Variable layer heights | `Metadata/layer_config_ranges.xml`, native per-object `layer_height` | Exact single upright/unscaled source; output now uses real positive-extrusion Z-step validation rather than `;LAYER_CHANGE` comments |
| Positive/negative modifiers | Native 3MF component `modifier_part` and negative part metadata, common source-verified volume exporter | Single-material native component fixtures; below-bed and unverified multi-material combinations remain restricted |
| Prime tower position | Native `wipe_tower_x`, `wipe_tower_y` through common profile mapping | Independent actual tower-deposition relocation A/B; version-specific qualification |
| Directional flushing | `flush_volumes_matrix` in native process/project settings | Native CLI can recompute matrix from selected colours. Research-only process-versus-3MF A/B and purge-in-tower comparison; recorded matrix alone is not evidence of changed deposition; no production manual override until measured effect and per-job audit |
| Printer submission / ACE addressing | Existing MakerVault printer connection protocols, not CLI catalogue IDs | Physical routing remains independently unverified; offline colour/tool qualification is not feeder-address qualification |

## Feature-parity admission and research boundary

MakerVault uses the same Orca-family source exporter and native printer,
filament, process, colour and bed settings as its other slicers. The
two-model colour-painting route is no longer blocked merely because two
models are present: the 2.0.0.7 native fixture deposited the correct two
logical materials inside each of two separate source models (four tools
total), with seam/fuzzy masks and identical variable-layer bands on both.
The backend and editor now admit this **exact reviewed combination**.
The per-model material auditor still rejects cross-model extrusion.

An exact future release can independently qualify the one-model native
material route through the installer/worker's feature receipt; it does not
inherit the reviewed 2.0.0.7 two-model exception. The user-selected version
is never replaced with a fixed bundled executable.

The following tests are deliberately **research-only**, and do not silently
enable a capability in the slicer UI:

- A T-shaped underside with separate support enforcers, blockers and mixed
  regions. The previous automatic-support baseline produced zero deposited
  support, so its zero-blocker result cannot establish support blocking.
  The diagnostic now clips full extrusion paths into wing footprints and
  includes a manual-enforcer positive control.
- Opposing layer schedules on separate painted models, with both native
  prime-tower states tested. The initial prime-tower-on case exited native
  print validation 205. Retaining a shared schedule is currently the only
  production-admitted two-model path.
- Per-object sparse infill on exactly two independently painted models.
  The 2.0.0.7 real G-code A/B increased the second cube's measured
  extrusion from 34,986.85 mm to 61,664.65 mm when requesting 15% versus
  55%, while the first cube stayed at 35,232.44 mm. The backend and
  workbench now admit an override on the **second model only** with
  `sparse_infill_density` and no variable-layer, support, modifier or
  extra per-object settings. This is native process metadata inside the
  shared 3MF model, not re-slicing or synthetic G-code.
- Two-colour source painting plus a contained 25%/50% infill modifier. This
  uses an internal exact marker, an independent two-preset palette, strict
  printable-only facet validation and a true source-local G-code differential.
  Neither normal worker payloads nor browser requests can activate this
  experiment before native acceptance and appropriate production audits.
- Right-face seam enforcer, blocker and left/right mixed seam masks. The
  spatial diagnostic counts first positive-E outer-wall starts by deposited
  layer; changing G-code size or extruder command count does not qualify it.

Manual directional purge volume controls remain disabled because both
process and 3MF matrix placement produced no measured native purge effect
in the 80-versus-260 comparison. Five-/eight-logical-tool fixtures were
rejected by the 2.0.0.7 native CLI. Neither the UI nor the offline planner
may infer a 16-colour logical palette from an ACE hardware daisy chain.
Physical feeder routing and print submission are separate qualifications.

The optional CI research executable is a **checksum-pinned third-party
repackage** and is **not an approved MakerVault installation or release
source**. The production installer accepts only publisher-authenticated
packages. Ordinary green workflow status is not a substitute for the
per-feature effect checks or official-binary acceptance.

## Current implemented boundary

The backend now admits the *exact qualified version* for support, seam, fuzzy
and variable-layer edits on one source, including colour-painted native
multi-material jobs. Every regular semantic mode is derived from the
**shared** `apply_semantic_modes` mapper and applied to a disposable process
JSON, not persisted back into the user's original preset. The isolated worker
uses `anycubic_process_contract.validate_anycubic_semantic_process` to
cross-check facet annotations against those exact settings.

Three/four-material and combined semantic/layer native fixture programs are
wired to the manual official-DEB acceptance path. Failing or unavailable
native tests remain `failed` or `not_tested`, respectively. The
publisher's Linux APT HTTP 403 problem prevents the final authenticated
native executable qualification at present.

**Not granted by the mapping:** unrestricted multi-model semantic painting beyond the reviewed two-object combination,
combined modifiers plus multiple logical materials, custom directional purge
volumes, five-plus native materials, physical ACE slot indices, automatic
printer upload or verified physical printing. These require separate native
G-code evidence or printer-specific hardware tests, not removal of arbitrary
version checks.

## Regressions and merging

- `backend/core/tests/test_slicer_execution.py`: backend admission
  for qualified single-source semantic/layer and coloured multi-material
  combinations, plus unqualified-version/model/transform rejection.
- `backend/core/tests/test_slicer_anycubic_native_process.py`: shared
  Orca-family native process settings, selected preset preservation.
- `slicer_worker/tests/test_anycubic_process_contract.py`: independently
  reject missing or incorrect support/seam/fuzzy CLI process modes.
- `slicer_worker/tests/test_anycubic_native_project.py`: source facet and
  variable-layer 3MF round-trip, three/four material vectors.
- `scripts/probe_anycubic_kobra_x_3mf.py`: actual official CLI native
  fixture suite, separate high-risk effects and source-local deposit audits.

Do not regard a passing Python contract run as official native binary
qualification. PR integration also must reconcile upstream main-branch
changes before merge; newer release/platform fixes must not be discarded.
