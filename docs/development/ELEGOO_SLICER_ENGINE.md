# Elegoo Slicer engine — native qualification and merge boundary

This integration uses MakerVault's existing slice workers, 3MF exporter, painting
masks, audited G-code and owner-scoped profile imports. The native slicer itself
is **not** forked or rebuilt.

## Installer versus capability approval

Official Linux AppImage releases are discovered dynamically. Users can install,
select, update, roll back and remove published compatible versions. The
**advanced-feature** qualification below is scoped to the unchanged official
Elegoo Slicer **1.5.3.5** native binary. It is not an installer version lock.
OrcaSlicer's existing reviewed-version workaround remains unchanged.

## Verified software paths

The mandatory real-binary workflow
`.github/workflows/elegoo-native-smoke.yml` checks:

- Centauri Carbon, Centauri Carbon 2, and third-party Creality K1 profile
  slicing with positive extrusion;
- source-local four-face seam enforcers, full and partial-height blockers,
  mixed enforcer/blocker masks, with actual native nozzle offsets;
- localized support enforcers, colour painting, four-colour source-face
  deposition, partial selective fuzzy, and the tested two- and four-tool
  CANVAS colour/support combinations;
- independently audited support+fuzzy, seam+fuzzy, colour+seam and
  colour+fuzzy pairs;
- native modifier, negative-volume, multi-model, variable-layer,
  material-tool and worker isolation smoke tests.

The production worker must independently validate the original geometry,
facet states, trusted machine settings and actual deposited G-code.
A successful research fixture never disables these checks.

## Limits requiring independent native evidence

Single paint channels and the specific above combinations have acceptance
evidence. This does **not** establish every possible mixed plate:

- semantic painting **with variable layer bands**: new explicit native
  `scripts/probe_elegoo_paint_layers.py` checks support, seam and fuzzy on
  actual mixed G-code, alongside the production positive-E layer-height audit.
  Official real-binary acceptance passed all three individual enforcers with
  simultaneous 0.12/0.24 mm deposited bands. They are admitted for one
  upright, unscaled, single-material model with no additional channel or
  modifier, using the normal 3MF worker validator and *both* independent
  source-local painting and actual positive-E layer audits.
- semantic painting **with modifiers or negative volumes**: nested modifier
  source geometry and painting facet identities require joint native 3MF
  acceptance and independent post-slice geometry/seam/support audits.
  Combining two individually passing tests is not a sufficient proof.
- arbitrary multiple printed models, arbitrary transforms or multi-material
  mixed settings are not approved by the narrower source-local fixtures.

The selected official Creality K2 0.4-mm preset reports cut-retraction
distance 30, outside the native 1.5.3.5 declared accepted 10–18 range; its
known incompatible preset remains unavailable. Do not silently clamp the
vendor setting or replace the official executable. Other K2 variants require
their own qualification.

Hardware proof, including CANVAS feeder behaviour, firmware tool commands and
live printer submission, remains in issue #37 and is not inferred from a
successful CLI slice. MakerVault's existing user-confirmed printer submission
path remains available where otherwise permitted.

## Merge review

Confirm every mandatory latest-head workflow, compare against the current
main branch, and review the explicit outstanding compatibility boundaries.
Deferred pinned Bambu/Prusa image tests are a separate opt-in final regression,
not proof automatically supplied by passing Elegoo-native checks.
