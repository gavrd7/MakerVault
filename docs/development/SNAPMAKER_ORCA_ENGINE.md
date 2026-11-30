# Snapmaker Orca — native MakerVault engine integration

## Mixed editing workflows verified with Snapmaker Orca 2.4.1

The native acceptance suite checks the following combinations against the emitted U1 G-code.

- One upright model can carry seam, support and fuzzy-skin enforcers on distinct faces. The tests measure wall starts, support extrusion beneath a ledge and texture on a separate wall.
- Rotated models can carry partial seam enforcers, blockers or opposing masks. For these cases the audit compares native outer-wall starts with the original painted polygons at each sampled layer.
- Wall-loop and density overrides reuse MakerVault’s native modifier volumes. One-wall and five-wall test slices differ in deposition inside the selected region, including on a colour-painted model.
- A four-head model with a cutter can carry seam or support and fuzzy painting. Prime tower relocation on a two-colour seam-painted model moves the generated tower by the requested XY displacement.
- Opposing support masks on two separate horizontal ledges switch native support generation to automatic. Swapping the masks switches which ledge receives support.
- Seam enforcers can coexist with variable layer bands or with plate-space negative volumes. All six cutter primitives and a two-cutter plate are covered in single-material and two-material runs.
- Separated models can use independent layer schedules. This includes a colour-painted model alongside an unpainted neighbour. For multi-tool plates with differing schedules, MakerVault temporarily disables the native prime tower for that slice; the saved process setting remains unchanged. The official 2.4.1 CLI rejected the tower-enabled fixture with exit 205 and reported that all objects must use the same variable layer height when using a prime tower.

The reproducible cases are in `scripts/qualify_snapmaker_semantic_plates.py`. Physical U1 print validation remains tracked in issue #37.

The [release qualification](#release-qualification) records the software coverage for [PR #218](https://github.com/gavrd7/MakerVault/pull/218). Earlier experiments are retained as development history. Physical U1 validation is tracked in [issue #37](https://github.com/gavrd7/MakerVault/issues/37).

## Integration architecture

Snapmaker Orca is a distinct `snapmakerorca` engine identity using the official
`Snapmaker/OrcaSlicer` 2.4.1 executable and its native machine/process/filament
presets. No C++ rebuild, upstream source modification or competing slicer UI.

The shared MakerVault infrastructure owns the workflow: authenticated profile
import and inheritance; model selection, placement, rotations and per-object
process settings; 3MF encoding; native colour/material palette preparation;
process/bed configuration; thumbnails/G-code preview; isolated slicer worker;
engine installation/rollback; desktop and mobile workspaces.

**Submission policy:** The owner can explicitly acknowledge unverified U1 hardware and submit a completed native G-code file through the selected printer’s existing authenticated Snapmaker/Moonraker connection. This is **not** physical validation: the printer must be registered as a U1, the artifact must belong to that exact printer and pinned engine version, and the existing current-idle, status, model-match, upload confirmation, and uncertainty safeguards still apply. No automatic dispatch, retries or fictional hardware verification.

## Verified real pinned native binary tests

Exact official AppImage:
`Snapmaker_Orca_Linux_AppImage_Ubuntu2404_V2.4.1.AppImage`

SHA-256:
`2b5117e22d04a3a27bcdfc5a873c55d28ff3b7ce9721946de1f134fa97d2cc06`

The `snapmaker-native-smoke.yml` workflow downloads this official executable,
checks its SHA-256, extracts its AppRun and uses the official U1 0.4-mm machine,
0.20-mm Standard process and native Snapmaker PLA Basic filament. It exercises
the existing MakerVault worker, not an independent slicing implementation.

Actual passing offline acceptance evidence (29 November 2026):

| Test | Evidence |
| --- | --- |
| Official native STL | 103,099 bytes G-code with extrusion |
| Existing MakerVault Orca-family runner, STL | 101,977 bytes G-code |
| Standard compound 3MF multi-object plate | 149,834 bytes G-code |
| Independent per-object 2-wall/15% versus 5-wall/37% settings | Right/left extrusion ratio 1.726 |
| Reversed independent object settings | Right/left ratio 0.579, proving the changed toolpaths follow the settings, not position |
| Two native tools | T0 and T1 each deposited 3,707 moves in its intended separate model region |
| All four official U1 logical tools | T0–T3 each deposited 3,707 moves in its separate model quadrant, 2,597,430 bytes G-code |

Each generated fixture is tested with verified source geometry, bounded
container input and the shared extrusion audit. Toolpath counts do **not**
prove physical U1 printheads, actual installed spool mapping, firmware
handshakes, colour-boundary quality or a successful printed part.

The native tool count comes from the **resolved selected child machine profile**,
not a hard-coded UI limit. U1's 0.4 nozzle child declares four nozzle diameters
and overrides its parent. Other printers can report different nozzle counts;
extra unqualified tool counts are not automatically enabled.

### Resolved upstream CLI crash

The official v2.4.1 binary originally SIGSEGVed in
`DynamicPrintConfig::normalize_fdm()`. Source
`src/libslic3r/PrintConfig.cpp`, lines 7892–7897 dereferences
`nozzle_diameter` when `wipe_tower_filament` exists, while the native
U1 process preset lacks the machine's nozzle vector at its independent
normalization stage.

The fork-specific MakerVault adapter now derives this exact nozzle vector
from the selected authenticated machine profile and inserts it into **only
ephemeral CLI JSON** when required. Stored upstream profiles and printer
settings are unchanged. The official AppImage then passes real slicing.

## Implemented MakerVault routes

- Source-native, owner- and version-scoped JSON inheritance, custom profiles
  and exact `compatible_printers` checks for U1 materials/processes
- Existing global process settings, per-object walls/infill, build plate and
  surface/temperature selection, default filament display colours
- Normal STL and multi-object 3MF generation; native material palette and
  physical-slot ID to logical tool ordering through shared MakerVault routes
- Two-to-four *offline-qualified* independent logical toolheads for separate
  unpainted models, using exact selected native machine topology, not physical
  bay indices. A printer adapter need not be online merely to classify the
  native **offline slicer** architecture
- Existing desktop/mobile workspace controls, official profile browser,
  native bed inspection, thumbnail and G-code paths
- Explicitly acknowledged upload and print through a registered U1 connection

## Release qualification

The official 2.4.1 Linux binary runs through MakerVault’s existing isolated Orca runner.

- A single colour-painted model can also carry support, seam or selective fuzzy painting, including support and fuzzy masks together. The shared exporter retains the original facet masks. On a two-colour bracket, the worker measured 1,151 support moves and 1,763 short textured wall moves in the selected regions, alongside deposition by both tools.
- Single vertical seam enforcers and blockers on front, back, left and right faces are checked against real layer starts. On multi-tool output MakerVault checks the base-material perimeter. The two-colour cube moved 90 of 90 base-tool starts to its annotated back face.
- Native density modifiers and negative volumes use the existing box, cylinder, sphere, cone, disc and torus meshes. Tests cover moving and pairing density regions, two independent cylindrical cavities and a world-space region crossing two printable models. For curved cavities, the native layer height determines the sampling plane.
- The heterogeneous plate test checks extrusion in 24 separately positioned footprints. The desktop and mobile preview, library-save, upload and print controls were exercised in Chromium at 1,440 and 390 pixels using simulated server and printer responses.
- U1 upload and print start require explicit acknowledgement. Physical communication, toolhead routing and confirmation on real hardware remain in issue #37.

A painted model with two to four materials can carry independent density regions and cutouts in any of the six primitive shapes. Four-tool tests measured extrusion from every tool on the source and zero paths inside every cutout. The two-colour bracket also combined support paint, fuzzy skin and a cutout in one slice, with 1,151 support paths, 1,731 textured wall paths and zero paths through the cavity.

A painted model can also use variable height bands. Both the two- and four-tool cases measured 0.12 mm layers from Z 2–8 mm and 0.24 mm from Z 11–17 mm.

The native painted-object integration now uses the shared 200-model plate admission limit, bounded by geometry, archive and G-code budgets rather than the original 12-model test fixture. The four-tool pair deposited all four materials on each model. Independent per-source/tool positive-extrusion verification is required, and overlapping bounding boxes alone no longer cause rejection; ambiguous toolpaths are never credited to either model. Expanded native acceptance requires CI confirmation.

The two-colour bracket also passed with variable layers, support, fuzzy skin and a cutout together. The worker verified both height bands, 1,431 support paths, 1,632 textured wall paths and zero deposition in the cavity.

A two-colour seam-painted model can include a fully enclosed axis-aligned box cavity. Counting the exterior contour separately from the cavity perimeter verified 87 of 90 starts on the painted back wall, versus zero of 90 on the same model with the seam annotation removed. Single- and two-material jobs also support open box cavities and boxes rotated on all three axes. The seam audit transforms wall segments into cutter coordinates and preserves exterior faces where the cut opens onto the shell. Native tests include an open rotated cutter and an otherwise identical unpainted control.

The native semantic workflow uses the shared 200-model plate budget. Each source-local support, seam or fuzzy region is audited against native G-code. Rather than requiring separated bounding boxes for all source geometry, the acceptance gate now checks exclusivity of transformed painted-mask regions; genuinely overlapping masks still cannot be independently credited. Native support generation mode remains a process-level choice, while a per-object `enable_support` override is mapped via native 3MF (the official binary's reversed-object A/B acceptance is required). Independent U1 toolheads use native prime volume and tower controls; a shared-nozzle directional flushing matrix is not exposed. Future printers with more tools require their own native profiles and qualification.

### New integration qualification gates

- Multi-model, surface-painted native modifiers now preserve each model's original base tool and painted material facets in **independent component assemblies**. World-space regions are mapped onto every model they intersect, including a cutter spanning two models; no geometry is welded or recreated. The exact isolated worker separately validates each nested native region against the shared modifier validator, then validates the complete flattened plate, palette and paint against the existing 3MF worker. Native G-code must pass the existing geometry-aware region and material-deposition audits. The pinned binary CI now exercises two independently painted negative volumes and a shared cutter; these are **not claimed as passing until CI completes**.
- Individual per-object U1 support enablement is serialized as an existing native object process setting. Disabling support on an object with explicit painted support annotations is rejected rather than silently losing those annotations. The official native CI checks real support extrusion on two identical overhangs with reversed per-object toggles; **pending CI completion**.
- Multi-model semantic audits compare each transformed painted-mask volume rather than excluding all intersecting source bounding boxes. Actual overlapping proof regions remain blocked unless independent G-code evidence can distinguish them. This is an evidence-integrity rule, not a native slicer model-count restriction.

## Development strategy

Reuse and translate existing MakerVault interface data to upstream-native
Snapmaker preset fields and 3MF/G-code conventions. Prefer an exact real
fixture for each feature; do not recreate Snapmaker Orca, hard-code a
particular printer as a global UI limit, or alter working engine behaviour.


## Historical integration notes

The entries below record the restrictions at each earlier stage. The release qualification above supersedes those restrictions.

### Single-model positive modifier qualification (offline production path)

The unchanged Snapmaker Orca 2.4.1 AppImage passed the **production**
modifier worker structural marker and `audit_modifier_positive_e`, in addition
to the real native baseline / upper / lower / paired A/B effect comparison.
The modified Z region deposited **2.717×** baseline positive extrusion,
while the unaffected control region remained at **1.000×**. Reversing the
modifier Z position reversed the affected region and two independent box
modifiers affected both intended regions.

Only **one printable model**, **model-local positive box** modifiers whose
sole process setting is `sparse_infill_density` may use this exact native
offline route. Admission is enforced by
`slicer_modifier_volumes.validate_native_modifier_execution`, not a
frontend-only flag. Production worker structural, geometry and G-code
audits remain in place. Other shapes, negative, world-space and composite
volumes, colour/painting combinations and printer dispatch remain gated.

### Current genuine-native research: paint and negative volumes (29 November 2026)

These experiments are CI diagnostics, **not approved MakerVault operations**.

- **Native split-surface colour:** MakerVault's real polygon-based
  `build_plate_3mf` emitted one painted 20-mm cube with two and four native
  logical tools, and the official v2.4.1 worker did generate G-code. **Both
  requested palettes emitted only T0**. Adding the upstream-recognized
  `Snapmaker_Orca:3mfVersion` alone did not enable coloured extrusion.
  Supplying **both** upstream-native `Application=Snapmaker_Orca-2.4.1`
  and the 3MF version changed the native parser path, but **the exact
  official CLI rejected that incomplete project with exit 232** rather
  than producing valid toolpaths. The pinned official fork source
  `src/libslic3r/Format/bbs_3mf.cpp` recognizes `paint_color` and
  `mmu_segmentation_facets`, but importing paint metadata does not prove
  that the CLI applied multi-colour segmentation. An actual fork-native
  project settings/filament payload with independent positive-E tool
  deposition is needed before enabling colour painting.
- **Native negative-volume subtraction (superseded initial result):** the first
  uncut control contained zero interior extrusion and was correctly rejected.
  The strengthened control now produces **1,140** interior positive-E crossings
  versus **zero** for an independent axis-aligned negative box; the exact
  official 2.4.1 CLI and worker structural/subtraction audit passed. The
  single-box offline mapping is now enabled, while unverified complex and
  composite cutters remain blocked.
- The source-generated test projects and real-native probes live in
  `scripts/build_snapmaker_paint_fixture.py`,
  `slicer_worker/snapmaker_paint_probe.py` and
  `slicer_worker/snapmaker_negative_probe.py`. They reuse MakerVault's
  ordinary 3MF encoder and isolated Orca-family runner. No upstream
  executable was patched or forked.

### Additional real-native acceptance and offline gates (29 November 2026)

The exact official U1 2.4.1 AppRun has since passed additional tests:

- **Combined two-tool and per-object process effects:** T0 and T1 deposit within their own physical model XY regions while 2-wall/15% and 5-wall/37% native per-object settings give extrusion ratios of **1.726** and **0.579** when swapped. The corresponding mixed offline MakerVault admission is enabled; all other mixed editing channels remain gated.
- **Variable layers:** the shared MakerVault `layer_config_ranges.xml` builder produced 0.12-mm increments over Z=2–8 mm and 0.24-mm increments over Z=11–17 mm. The existing post-slice actual-G-code audit remains required. One upright/unscaled, single-material model only; supports/process combinations still preflight as usual.
- **Subtractive negative box:** after strengthening the control, the unchanged official U1 process emitted **1,140** extrusion paths through the uncut test interior and **zero** with the independent axis-aligned negative box. The structural and post-slice negative-G-code audits passed. The release gate enables this one-box single-model native route offline, not mixed/world rotated or arbitrary cutter shapes.
- **Native U1 prime tower:** a default native two-head 3MF generated **40,018** prime-tower deposition moves with **100** tool switches, separate from model deposition. This validates the selected official process's existing native tower output, **not** user-adjusted tower position, custom flushing matrix, or a real U1 toolhead handshake.
- **Painted facets:** the official U1 Color Mixing process still emitted only T0 for the two-colour painted project; this does **not** qualify colour surface mapping.

Positive G-code results are evidence for the exact pinned binary and fixture.
They do not permit hardware print submission, and the unqualified feature
admission restrictions remain in place.

### Official 2.4.1 native component-paint discovery and release gate

The original unmodified U1 CLI accepted MakerVault's direct-mesh
`paint_color` 3MF geometry but generated **T0-only** output. Inspection of
Snapmaker's upstream `bbs_3mf.cpp` identified the cause: the component-volume
import path calls `mmu_segmentation_facets.touch()` after recovering 3MF
triangle paint states, while the direct-mesh import path does not.

Repackaging the **same unmodified source polygons, tool indices and filament
presets** as one standards-compliant mesh object referenced by one component
object, with a small native project filament vector, produced:

- **Two tools:** 4,586 T0 and 2,625 T1 moving positive-E paths **inside the
  painted model**, not merely prime-tower extrusion.
- **Four tools:** 4,151 T0, 2,623 T1, 2,619 T2 and 2,636 T3 model-region
  moving positive-E paths. Actual output size was 2,765,965 bytes.
- The binary was the original SHA256-pinned Snapmaker Orca 2.4.1 AppRun;
  no native source rebuilding, API emulation or G-code postprocessing.

MakerVault now has `slicer_snapmaker_painted_project.py` to make the same
single-model source-faithful component mapping from authenticated owner-native
profiles and validated MakerVault masks. The isolated worker explicitly
checks exact component identity and one bounded 2–4 tool project sidecar;
it reuses the existing ordinary 3MF validator on a reconstructed original
3MF to reject other metadata/geometry. The backend additionally checks
that every selected native tool deposits moving positive E in the source
model footprint. Both desktop and mobile reuse the existing colour painting
editor. This native output scope has **software-only qualification**, with optional acknowledged submission handled separately, and is **awaiting the newly mandatory
production worker smoke and backend regressions**. Do not confuse previous
direct CLI proof with a completed end-to-end release qualification.

Using the fork's `Application=Snapmaker_Orca-2.4.1` identity is deliberately
avoided: official native source compares that version to an unrelated
internal SLIC3R_VERSION (01.10.01.50) and exits 232. The generic standards-
compliant component route works without the upstream version workaround.

### Earlier parity investigations

The official 2.4.1 binary is **not** rebuilt, patched or replaced to
implement any of these. Everything below remains unapproved for production
feature admission until the relevant positive-E or spatial output proves the
requested effect, not merely that a 3MF was accepted.

- **Colour painting combinations beyond the verified route:** direct-mesh
  3MF is T0-only, but **component-wrapped single-model native colour** is
  verified on T0/T1 and T0–T3. Additional mixed features, painted multiple
  objects, physical toolhead transitions and release workflow checks remain
  unverified.
- **Support enforcer: qualified for one-model offline U1 slicing.**
  `scripts/build_snapmaker_semantic_fixture.py` creates the same source
  overhang with and without its `paint_supports=4` polygons. The native
  A/B measured **1,079 positive-E support moves beneath the painted right
  ledge, zero under the unpainted left ledge and zero when removing the
  annotation**. The exact worker production-placed 3MF also produced
  **852 model-region support-E moves** using the original U1 process and
  native `normal(manual)` support setting. The existing shared painted facet
  builder, 3MF validator and per-job output audit now support this one
  upright single-material enforcer mode; blockers remain gated.
- **Selective fuzzy: qualified for one-model offline U1 slicing.**
  Identical source-facet A/B produced **3,323 short outer-wall extrusion
  moves on the painted front face versus zero on the unpainted back**, and
  the exact production worker route produced **3,905 short model-region
  native outer-wall E moves**. MakerVault uses Orca's native
  `fuzzy_skin=none` painted-only mode plus the same validated polygon
  export. Other mixed edits remain separately gated.
- **One full front-face seam enforcer is now mapped offline:** original U1
  2.4.1 with exact source-identical 3MF and an ephemeral native
  `seam_position=random` process located **79/80 physical layer starts
  on the annotated front face**, versus **35/80** on the equivalent
  unpainted control. The shared Prusa/MakerVault fingerprinted vertical
  surface validator constrains admitted masks to one front region, one
  upright unscaled single-material source model. A new Snapmaker-specific
  per-layer positive-E outer-wall auditor rejects wrong-face G-code.
  Original aligned seam preference did **not** qualify and is never
  substituted. The full-facet native A/B and worker G-code tests are now
  mandatory, with final branch CI still required. Back/left/right and blockers remain unqualified; physical U1 submission is optional with an explicit owner acknowledgement, but physical results remain unverified.
- **User-positioned prime tower now mapped for offline U1 2.4.1 multi-tool jobs:**
  the unchanged binary's exact two-run positive-E centroid comparison
  showed **+30.0 mm X / +10.0 mm Y** displacement for those native
  `wipe_tower_x/y` deltas. MakerVault's original Orca plate-position
  control now uses its existing validated native-process-only helper for
  Snapmaker U1 too. The helper rejects nonfinite/out-of-bed positions;
  the original user-owned native process is never overwritten. The real
  native acceptance is mandatory, and physical toolchange/print approval
  remains blocked.
- **Colour-surface diagnostic:** additionally compare whole-face paint facets
  against the arbitrary split-surface patches on exact unchanged geometry;
  this isolates unsupported native facet mappings from small-area clipping
  without silently treating metadata as T1–T3 deposition evidence.
- **Official U1 prime-volume print setting is now empirically qualified**
  through MakerVault's existing `prime_volume` process override, rather
  than through a false CFS/AMS directional flush-matrix mapping. With
  unchanged official 2.4.1 U1 process/printer/filament and the same
  independently routed T0/T1 plate, changing `prime_volume` from 15 to
  90 mm³ increased genuine moving **prime-tower positive-E from
  1,335.423 to 4,962.362 mm** while preserving both model toolheads.
  CI now requires this response. This establishes process tuning only,
  not user-defined independent-head purge scripts or real printer firmware.
- **Custom flushing:** U1 has independently reported nozzle/toolheads,
  while Orca's current MakerVault directional `flush_volumes_matrix`
  adapter is for a **single-nozzle** CFS/AMS changer. Do not apply that
  matrix to U1 just to light up a control: map source-native independent
  head changeover/wiping only once its semantics and resulting deposition
  are verified.
- **Printer submission:** explicitly available at the owner’s request using
  the existing Snapmaker or Moonraker connection, and only for an exact
  2.4.1, completed MakerVault-owned U1 slice matching the target printer.
  The UI requires an explicit acknowledgement of unverified hardware and
  tool mapping; ordinary printer readiness and upload/start checks remain.
  This is not a hardware pass, and the untouched physical-validation
  checklist remains open in [issue #37](https://github.com/gavrd7/MakerVault/issues/37).

### Earlier seam qualification plan

Require the final exact U1 full-front seam 3MF and per-job native seam
audit regression to pass in GitHub CI, then verify desktop/mobile editor
slicing and the entire owner-native profile flow. Probe combined
support/fuzzy/colour edits and further modifier combinations with real
positive-E regional controls before lifting those constraints. Keep the
original binary, physical U1 printer-submission protection and independent
toolhead semantics unchanged.
