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
- single-source semantic painting **with per-object infill**: official
  source-identical A/B tests at 5% and 60% infill independently retained
  painted support, seam and fuzzy effects. The qualified `sparse_infill_density`
  setting alone is accepted for each single channel; no other object override,
  mixed paint, modifier or layer combination is implied.
- seam enforcer **with one positive modifier**: official 1.5.3.5 G-code
  retained 89/89 seam starts and increased extrusion in the changed region by
  1.87×, with the control region unchanged. Production admits one unrotated
  independent world-space *box*, using one validated infill modifier and one
  upright, single-material seam-painted source. The native 3MF is validated
  twice in the worker, and the worker and backend retain independent positive-E
  modifier and source-local seam audits.
- seam enforcer **with exactly one independent world-space negative box**:
  native 1.5.3.5 verified an 8 mm interior cutter with 88/89 correct
  seams, under random and aligned strategies. The 16 mm cut moves the
  native seam off-target (49/89), so this is CONDITIONAL, FAIL-CLOSED slicing.
  The signed worker verifies one original seam-painted printable source,
  one negative component and zero deposited paths within the cutter.
  The backend independently verifies the original source-local painted
  seams before G-code may be retained. Failed larger cuts are rejected.
  Other shapes and mixed modifiers remain unqualified. Arbitrary positive modifiers, other painted channels,
  scaled/rotated parts and nested mixed features need separate qualification.
- arbitrary multiple printed models, arbitrary transforms or multi-material
  mixed settings are not approved by the narrower source-local fixtures.
- native 1.5.3.5 four-tool CANVAS colour with variable layers requires an explicitly disabled prime tower; the tower-enabled experiment exits 154. Two-tool colour + variable layers retains its existing behavior.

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
The pinned Bambu Linux AppImage candidate runs for this PR in review and must
pass independently. The Prusa reviewed-bundle workflow is scoped to Prusa-specific
branches or an explicit `full-native-ci` request; its deleted reviewed release
asset is tracked in issue #221. A skipped reviewed-bundle run is not native
Prusa qualification. The ordinary Prusa worker contract remains mandatory.

## Newly qualified CANVAS colour and variable layers

Native 1.5.3.5 A/B verified two-tool colour-facet deposition and 0.12/0.24 mm deposited layer bands. The production contract now admits one untransformed two- or four-tool painted source, with original bounded layer-range XML and separate material and layer G-code audits. The four-tool native experiment passed with the prime tower disabled (all four tools, 116 deposited layers and both bands); the tower-enabled variant exited 154. The worker checks the effective process setting independently. The expanded production contract requires fresh mandatory CI qualification.


### 2026-12-02 expanded native painting qualification

The unchanged 1.5.3.5 AppRun passed independent A/B source-local audits for
support + seam and support + seam + fuzzy on one model; two independently
seam-painted models; two independently fuzzy-painted models; and separate
support- and seam-painted models. The production contracts now admit these
narrow cases, and the official native workflow runs mandatory acceptance
for each. All multi-model jobs still require owned source geometry, a signed
single-material worker request, a structurally validated 3MF, independent
non-overlapping painted target regions and individual deposited G-code audits.

The original seam-painted single-source fixture also passed positive cylinder
and sphere infill modifiers, plus negative cylinder and cone volumes with
separate region and seam audits. Production admission includes these primitive
shapes while the same post-slice checks remain fail-closed.

A later independent A/B pass proved rotated support painting at exactly 90
degrees (31 positive-E support moves below the source mask), and uniformly
scaled fuzzy painting at exactly 120 percent (5,566 painted short-wall moves).
The source-space auditors now handle the trusted CC2 nozzle offset and the
3MF object's scale. Production admission is limited to one unmodified,
single-material source with those exact transforms and requires its existing
owner-bound facet/geometry checks and actual deposited-G-code audit.

The modifier sweep demonstrated one positive cone with a native 50% infill
override at the original 20 mm or 24 mm width/depth and one negative 6 mm
sphere cutter with the original 8 mm height and placement. Larger negative
spheres (10/12/16 mm) still deposited into the intended void; a 12/16 mm cone
failed the regional A/B effect. Only the independently verified dimensions
and settings are now admitted, and production G-code audits still fail closed.
Arbitrary multi-part modifiers, arbitrary rotations/scales and simultaneous
material/painting modifications remain unqualified.

The separate experimental native matrix tests other rotations and scales
and a three-model paint plate; none of these broader cases is enabled until
the evidence and corresponding production contract are reviewed. No physical
printer behaviour is inferred from this software-only evidence.


### 2026-12-02 independent three-model and object-wall parity

The unchanged official 1.5.3.5 native CLI independently qualified one
seam-painted model, one support-enforced model, and one fuzzy-painted model
on the same plate. Removing each original mask independently removed only
that source's effect (89/89 seam starts, 432 local support moves and 3,861
painted short-wall moves in the intact plate). Production now accepts only
the exact seam/support/fuzzy three-model order in addition to the previously
verified two-model pairings. The signed single-material worker validates all
three distinct painted source meshes and the manual support process; the
backend requires independently disjoint source targets and per-model G-code
audits. Other orders and additional model counts remain unqualified.

The source-identical official CLI also qualified a single semantic channel
(support, seam or fuzzy) with a *single* native object-level `wall_loops`
override at both 1 and 5 loops, retaining each channel's painted result
while extrusion totals changed by about 2×. As with the qualified 5%/60%
object sparse-infill overrides, this authorizes exactly one setting key
at a time, on an untransformed, single-material source. Combinations of
multiple object overrides remain blocked. Both native cases now have
mandatory CI acceptance on the latest PR head.

Independent source-removed A/B checks also passed support rotations at
45° and 180°, and fuzzy uniform scales of 80% and 150%. These discrete
source-native transformations were added to the previously qualified
90°/120% production gates, with mandatory native acceptance for all
six cases. Other angles and scales, arbitrary XYZ tilts, nonuniform
scaling and overlapping painted target regions remain unqualified.
