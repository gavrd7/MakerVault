# Cura native integration — design and merge gates

**Current status:** draft; the verified Linux AMD64 runtime is available to
accounts with standard slicer preparation permission after an administrator
installs it. The worker image bundles the already pinned UltiMaker public
signing key (fingerprint `1889 EAED 2DB9 3BF7 DFFB 3CA6 C1A1 B910 69C4 AF59`,
checked against the official Cura 5.14.0 detached signature). The former
staging flags remain optional operator off switches; ordinary Workbench slicing
does not need either flag set. Cura removal still requires an administrator,
PostgreSQL, the authenticated installer and the runtime protection checks.
The separate interactive preview endpoint retains its explicit administrator
opt-in; normal Cura work goes through owner-bound jobs.

Signed software tests cover Engine
Manager lifecycle, representative cross-brand profile selection and native
slicing, the shared desktop/mobile Workbench, and owner-bound SliceJobs
with private Library reopen. Matched-container tests exercise the queue
and browser separately from the signed lifecycle suite. The sections below
identify exact supported scopes and native limits; older entries describe
earlier design passes, not the current blocker list.

**Printer submission:** A saved single-tool Cura job with matching signed
machine provenance may use the existing MakerVault printer connection for an
explicitly confirmed upload or start. The output is immutable, matched to the
original owned printer and any explicit signed nozzle selection, and must still
pass the normal G-code, freshness, idle and transfer checks. Multi-tool Cura
jobs do not have verified feeder mapping and stay in the Library. The verified
5.14.0 store has a K1 Max profile, not a separate K1 or K2 profile; a K1 Max
profile is not a substitute. Software transport checks are not physical
printer approval.

### Edited STL plates use the shared Workbench

The authenticated browser regression drills a mesh, cuts it into two closed
pieces, moves, rotates and scales them, saves and reopens the private draft,
then runs a normal signed Cura SliceJob. The generated temporary STLs and
G-code stay owner-private. The native paths preserve both model identities
and the hole in the rotated part. The common solid editor runs on bundled
Manifold WebAssembly in development and production, not a Cura-specific
mesh editor or a cloud geometry service.

### Native wall and solid skin line widths

The qualified explicit-nozzle process can independently set outer-wall,
inner-wall and Cura solid skin widths as percentages of the nozzle.
Solid skin is Cura's shared skin role, not an internal-solid-only selector.
The native roofing and flooring widths follow the skin width where the
signed definitions alias them. Support clearance and ironing inset follow
the corresponding revised walls and skin rather than silently using the
profile's original widths. Sparse infill and its density remain separate.

### Native support interface density

The qualified signed-nozzle support settings expose separate native top
and bottom interface densities. The selected positive density determines
the grid pitch at that interface, not the other interface or layer count.
Cura can redistribute tree branches when the roof density changes, so
the area covered by either grid may change without changing its pitch.
Set the corresponding layer count to zero to disable that surface.
The bottom interface applies only where supports land on a model.

### Native sparse infill line width

The qualified explicit-nozzle Workbench process can set sparse infill line width
as a percentage of the selected nozzle. The native spacing is derived from the
same width, density and infill pattern, so changing width alone does not change
the requested density. Wall and skin widths are separate and are not changed.
Profile default, a whole-object density override and an explicit zero density
keep their usual meanings. The option is kept in the private job, draft and
portable recipe.

### Native prime-tower minimum volume and wipe

For a qualified two-tool prime tower, each logical tool can inherit its native
default or set its minimum tower purge volume per layer in mm³. Cura plans
the actual path, so changing one minimum can affect both tools. This is not
a directional flush matrix. Each tool can also choose whether Cura wipes
the other nozzle after it primes. A signed S5 witness measured independent
settings, unchanged model walls and wipe travel near the tower. Both tools
must still deposit in the requested footprint; the app returns no G-code
when that native audit fails. The options follow the tower in drafts,
portable plates and private Library records.

### Whole-object native shell counts

On the qualified plain signed-nozzle path, a printable object can inherit
the plate or explicitly choose its top and bottom shell counts. Zero opens
only the selected side on that object. MakerVault applies native mesh
settings to the matching prepared instance; bottom includes Cura's initial
bottom layers. This is not a regional shell modifier or a change to other
objects. Drafts, project archives and private Library results retain the
selected counts.

### Seam painting with automatic support

A qualified explicit single-tool nozzle can combine one owned seam-painted
model with native automatic supports, without a support paint mask.
Skirt, Brim and None keep their existing model adhesion meanings. The
worker binds the support switch with the seam atlas and saved job. Mirrored
seams do not change the generated support geometry. Cutter, modifier and
legacy multi-model combinations must still satisfy their existing scopes.

### Native first-layer line-width percentage

On the qualified plain signed-nozzle path, Cura can scale first-layer
paths by an explicit percentage of their current widths. This does not
change higher layers or reinterpret the percentage as an absolute width.
Brim and support brim track counts follow the signed width and spacing
expressions so a wider track does not widen a selected brim arbitrarily.

### Native support landing gap and independent interface layers

The bottom support gap applies only to support landing on a model. The
native build-plate-only mode does not land support on models, and neither
setting moves support that starts on the bed. Cura translates the selected
top and bottom interface counts to independent native interface heights
at the selected nominal layer height. Zero turns off only that interface;
omission retains the signed profile and does not enable supports.

### Native overhang support and adhesion dimensions

Qualified plain signed-nozzle plates can set support overhang angle and top
Z gap. Cura's normal supports and native trees use the selected angle and
gap under their own placement rules and round clearances to layer steps.
Setting support options does not enable supports. Skirt exposes loop count
and distance; an explicit count disables Cura's extra prime-length loops.
The profile's automatic priming is unchanged when the count is omitted.
Brim width derives its track count from the signed line width. Inactive
adhesion overrides are retained in drafts without changing the selected
adhesion. The existing signed printer boundary audit still checks every
generated support and adhesion path.

### Native first-layer depositing and travel feeds

The qualified plain signed-nozzle plate can set first-layer depositing
and travel speeds independently. These are Cura's first-layer leaf
settings, not a rewrite of the general print speed or adhesion profile.
The engine retains its native slow-layer ramp to normal motion and the
signed machine feed limits still apply.

### Native uniform layer height and direct feed controls

On the qualified plain signed-nozzle path, the normal layer height and the
first-layer height are independent optional plate values. The installed
signed nozzle bounds each selected height. The binder derives infill and
support thickness, support interfaces and raft sizing from the resulting
height pair without modifying or replacing the signed preset. Omitting a
value retains that preset's choice. Automatic adaptive layers remain a
separate plate control; independent per-object layer bands are not mapped.

The plate can also select native outer-wall, inner-wall, sparse-fill and
travel speeds. Cura keeps its own startup/slow-layer, signed material,
cooling and limited feed rules. The output audit measures actual positive
deposition and movement, not just reported configuration. Outer/inner
wall feeds also apply alongside the corresponding signed exposed-skin wall
aliases when an exterior pattern is selected. Speed settings are offline
slice intent only, not firmware or printer submission approval.

### Native plate density, walls and shell layers

The qualified plain single-tool Workbench exposes plate-wide sparse infill
density, wall loops and independent top/bottom shell layer counts. Empty
overrides preserve the signed recipe's existing settings. Density binds both
native spacing and the selected pattern; without an explicit pattern the
signed Cubic/Lines transition still occurs above 50%. An object's wall or
density override takes precedence over the plate. Zero density, zero top
layers and zero bottom layers are explicit choices, not defaults. Bottom
shell count controls both Cura's raised-underneath and bed-contact layer
counts; it does not change the selected number of top layers.

The prepared preview, private draft, portable 3MF recipe and owner-bound
queued Library result retain the choices. Signed output checks confirm that
a 70% Grid plate may contain an object with no infill and that top and bottom
can be changed independently without altering the mid-layer walls. These
controls do not expand painting, regional modifier or printer-print scope.

### Native exterior top and bottom surface patterns

On qualified plain single-tool plates with an explicit signed nozzle recipe,
Top and Bottom independently offer Profile default, Lines, Concentric and Zig
Zag. Top also offers native Monotonic Lines. Cura's native roofing pattern
applies to exposed top skin. Bottom applies the native flooring pattern to
raised undersides and the distinct first-layer selector to bed-contact skin.
The shared top/bottom pattern, internal solid fill and unselected surfaces
are not overridden. Cura classifies the actual exposure of the layer; faces
that share one physical layer do not have two separate paths.

The bridge checks the signed alias graph and keeps ordinary skin line width,
flow and feed on the special surface paths. Choices stay bound to the draft
recipe and receipt through preview, SliceJob, 3MF metadata and private Library
reopen. Bottom Monotonic is not offered: the first layer uses Cura's shared
skin monotonic flag, so enforcing the same order on bed-contact skin would
also change ordinary internal skin. No other slicer's pattern is treated as
a synonym.

### Native sparse infill patterns

The reviewed signed single-tool explicit-nozzle Workbench route offers
Profile default and native Lines, Grid, Triangles, Cubic, Tri-Hexagon,
Gyroid, Zig Zag, Concentric, Cubic Subdivision, Quarter Cubic, Lightning
and Honeycomb. Names keep their native Cura meanings. The bridge checks
signed spacing and orientation expressions and resolves only the
listed patterns; the profile-default cubic/lines choice remains unchanged.
A local density override retains the selected pattern and derives its own
spacing; 0% remains empty. No raw Cura angles or spacing are accepted.

The authenticated preview, owner-bound queue and drafts, portable plate
recipe, and private Library retain the choice. One signed solid-box
fixture measures native fill and unchanged model shells for all the
listed patterns; a two-model 70%/0% witness checks local density
composition. Painting and regional infill modifier scopes are unchanged.

### Native seam position

The reviewed signed single-tool explicit-nozzle Workbench route offers
Profile default (no override), Nearest (Cura Shortest, using the prior
planned nozzle position), Rear (Cura native per-model relative Back), and
Random. For Rear, signed X/Y expressions derive a model-relative target at
X=0, Y=half the signed plate depth. A fixed point on the build plate is not
the rear of each off-centre model. Native Sharpest Corner is not a
substitute for MakerVault's Aligned strategy; it remains unmapped. This
control does not change seam-paint admission or silently override painted
seams. The choice survives authenticated preview, owner-bound drafts,
portable recipes, queue, and private Library reopen.

The representative signed witness places two differently scaled cylinders
away from the build plate centre and checks each model's first outer-wall
moves and per-layer outer-wall lengths. The mobile Workbench test restores
the choice from an owner-bound draft and checks the saved native output.

### Native top-surface ironing

The reviewed signed single-tool explicit-nozzle Workbench route admits
No ironing, All top surfaces and Topmost surface only. Cura evaluates the
highest surface of each model independently, not just the tallest model
on the plate. The bridge binds the native signed speed, flow, spacing and
inset graph, and sends no raw user Cura settings. The owner-bound draft,
portable plate recipe, transient preview, queue and private Library retain
the mode. All solid layers is not mapped to top-surface ironing; it remains
unavailable. Painted, dual-tool and plain-only nozzle admissions are unchanged.

The signed representative witness uses two differently scaled stepped
models and distinguishes top-surface ironing from ordinary skin by
native low-flow deposition, while comparing all model walls. The same
signed app qualification runs Workbench controls in an independent bounded
matrix lane: this prevents the accumulated controls from starving the
Library replay budget, without changing individual slicing deadlines.

## Upstream architecture and comparison

- **UltiMaker Cura** (`Ultimaker/Cura`): Python/QML frontend based on Uranium; its instance/container stacks calculate effective settings from machine, extruder, material, variant, quality and user overrides. `resources/definitions/*.def.json` can inherit other definitions and contain formula-valued settings. Machine metadata may declare `platform` and `platform_texture`; definitions are not Orca printer presets.
- **CuraEngine** (`Ultimaker/CuraEngine`): separate native slicing executable with CLI and an Arcus/protobuf backend protocol. CLI slicing requires machine/extruder settings and correctly resolved values; it is **not** safe to treat a single Cura definition JSON as a complete printable profile. Cura frontend's `plugins/CuraEngineBackend/StartSliceJob.py` is the canonical reference for mesh and setting transfer.
- **Uranium** (`Ultimaker/Uranium`): setting stacks, definitions, expressions and object metadata. Inspect current upstream APIs before choosing whether to embed the frontend settings resolver or implement a strictly tested subset.
- **Existing MakerVault Orca-family engines**: JSON/INI-style native profiles, modified/negative volumes and painting tools, existing worker-based CLI adapters. Their key/value dialect and painting annotations must **not** be copied mechanically to CuraEngine.
- **PrusaSlicer**: independent INI handling is a useful precedent for engine-specific native ingestion, worker isolation and API/UI parity without pretending its native format equals Orca's.

Upstream references:
- https://github.com/Ultimaker/Cura
- https://github.com/Ultimaker/CuraEngine
- https://github.com/Ultimaker/Uranium
- https://github.com/Ultimaker/Cura/blob/main/plugins/CuraEngineBackend/StartSliceJob.py
- https://github.com/Ultimaker/Cura/tree/main/resources
- https://github.com/Ultimaker/CuraEngine/wiki/Building-CuraEngine-From-Source

## Development order

1. **Release and binary admission:** inventory official stable Cura/CuraEngine releases for Linux x86_64 and arm64 where applicable. Specify immutable source commits, checksums, license notices, resource-version matching, sandbox constraints, trust roots, uninstall/rollback and the common compatibility gate. Do not fetch arbitrary paths or execute unreviewed plugins/postprocessing. Keep multiple validated versions; never silently downgrade.
2. **Native catalogue:** discover version-specific official machine definitions (including cross-manufacturer definitions), extruder definitions, materials (XML `.fdmmaterial`), quality and intent `.inst.cfg` files, variants and buildplate variants. Respect visibility, inheritance, material compatibility, nozzle and quality constraints, catalogue search and automatic printer preselection. Imported assets remain candidate/untrusted until validated. Never translate formulas using Python `eval`.
3. **Slicing adapter:** design an isolated CuraEngine runner using the proven CLI or official backend protocol, with a deterministic resolved setting stack, per-extruder context, ordered meshes, cancellation/timeouts, resource limits and generated G-code verification. Check start/end G-code provenance and unsafe post-processing; use the normal MakerVault save/send/library/thumbnail workflow.
4. **Models and tools:** map model transforms/placement and multiple models; global, per-object and extruder settings; support blockers/enforcers and printable/infill modifiers; negative-volume alternatives; seam control; support control; fuzzy skin; adaptive layer heights; adhesion; multi-extruder/prime tower; compatible multi-material and tool assignment; bed types. Painting parity (colour, seam and support brushes) must be investigated individually; a Cura setting or plugin is not evidence of equivalent native per-triangle painting. No silent approximations or blanket false claims.
5. **Artwork:** reuse the shared, provenance-checked MakerVault bed pipeline. Cura definitions may point to `platform` model meshes and `platform_texture` images in bundled `resources/meshes` and `resources/images`; confirm paths for each supported release. Reuse existing safe image/mesh inspection, caching, attribution and procedural MakerVault fallback. Support all official compatible manufacturers, not only UltiMaker. Never fetch an imported profile's URL.
6. **UX and tests:** adopt the shared engine selector, profile search/import, editor, material/filament mapping, plate renderer, save/send flows and error reporting. Add unit tests for each native dialect/parser and capability; offline fixture-based profile/CLI tests; representative native CuraEngine coverage for supported setting rules and feature interactions; G-code structural checks; staging worker security and regression checks. Physical printer tests remain separate.

## Feature translation matrix (hypotheses, not verified implementation)

| MakerVault feature | Cura-side candidates | Acceptance requirement |
| --- | --- | --- |
| Printer discovery | Machine `.def.json`, extruder definitions | Official version-scoped, cross-brand profile matches; base inheritance |
| Filament/material | `.fdmmaterial`, material metadata and extruder stacks | Proper material + extruder compatibility and colour/temperature mappings |
| Process/quality | Quality `.inst.cfg`, intent and variants | Resolve setting-stack expressions safely and reproduce Cura defaults |
| Printer artwork | Machine `metadata.platform`, `platform_texture` | Official asset provenance, bounded validation, fallback |
| Models/transforms | CuraEngine mesh list + transformations | Multi-model plate parity and coordinates |
| Support modifiers | Support mesh / blocker and mesh settings | Verify emitted G-code and unsupported combinations |
| Per-object modifiers | Per-mesh settings / infill mesh | Positive/negative modifier semantics tested, not assumed |
| Adaptive layers | Adaptive layer settings in CuraEngine | Real variable-height G-code |
| Seams and fuzzy skin | CuraEngine settings | Equivalent user-facing controls where supported |
| Multi-material | Extruder train settings, prime tower | Physical printer capability checks; mapped tools and purge/prime |
| Painting tools | Cura tooling / mesh annotation / plugins | Establish genuine per-face colour/seam/support equivalents or label unavailable |
| Bed type | Buildplate variants and printer metadata | Real matched plate selection, not a cosmetic selector |
| Library / send | Shared MakerVault workflows | Slice, thumbnail, save, delete, print + error parity |

## Safety and compatibility rules

- **Source integrity:** only reviewed official source/release manifests, version-matched resources, bounded downloads, hashes and declared provenance. User profiles cannot choose upstream hosts, install binaries or provide runtime commands.
- **Expression handling:** machine definitions frequently contain formula strings; parsing them as data is not evaluating them. Use upstream-safe resolution in a restricted worker or a bounded expression interpreter with explicit tests, not `eval` or Python imports.
- **Printer neutrality:** separate slicer support from printer G-code flavour, firmware, extruders, bed geometry and host transport. Missing manufacturer profiles must not trigger automatic substitution from another engine or printer.
- **Security:** use fixed safe resource paths, no redirects to arbitrary domains, no shell execution or unreviewed plugins, strict per-file size/type limits, metadata-only first pass, isolation, cancellation and timeouts. Preserve license and asset attribution.
- **Release management:** support newly compatible upstream versions through a compatibility gate and pinned metadata; do not hardcode a single executable for all future versions.

## This first commit set

- Adds `slicer_cura_definitions.py`: fail-closed, non-executable inspection of Cura v2 JSON machine definitions, bounded local metadata inheritance and artwork basename extraction.
- Adds targeted unit tests for cycles, path traversal, oversize data and preservation of unevaluated expressions.
- **Not yet implemented:** the upstream resource loader, CuraEngine installation/execution, native profile registration, artwork downloads, painting, API/frontend wiring or feature parity. The next PR commits should implement and test these against real pinned upstream resources, not activate Cura prematurely.

## Merge criteria

Keep draft until CuraEngine runtime is gated; official profiles/bed imagery are functional; actual slices and G-code have been tested on multiple printer families; feature capability states are accurate; shared MakerVault functionality and main-branch fixes are preserved; CI/staging checks are green; unsupported tools are explicitly and narrowly documented. No mandatory real hardware approval for printers the maintainer does not own, but mark physical validation outstanding.

## Integration pass: CLI semantics and profile matching (7 December 2026)

Upstream source inspection verified that CuraEngine's `-s` binds to the **last selected context**: global, extruder after `-eN`, or mesh after `-l`. The candidate planner now models those three scopes in order, including separate settings for multiple STL objects. Source: `Ultimaker/CuraEngine/src/communication/CommandLine.cpp` and `src/Application.cpp`. This is still a non-executable planner and requires real pinned-binary acceptance before routing any worker jobs.

Upstream `Ultimaker/Cura/resources/quality/anycubic_kobra/anycubic_kobra_pla.inst.cfg` identifies its printer in `[general] definition`, not `[metadata]`. The parser now preserves that relationship and offers exact-printer candidate selection; inheritance-based compatibility between machines must be audited independently, with no cross-model substitutions. Cura ships machine `.def.json` and **separate** extruder `.def.json` files under `resources/definitions` and `resources/extruders`; both now participate in bounded catalogue inspection. Material packages may originate outside the Cura repository; their official provenance/version compatibility must be established before any download or registration.

**Not complete:** installer, actual settings-stack resolution, material and mesh compatibility, worker G-code, bed asset retrieval, colour/seam/support painting, API wiring, and live slicing.

## Worker-side offline runner foundation (7 December 2026)

`slicer_worker/cura_runner.py` implements a **worker-only** CuraEngine fixture execution path that is deliberately not imported or routed by the service. It accepts a pre-approved, executable SHA-256 and a version-matched printer definition digest, validates an STL in the same bounded scratch workflow used by other engines, prepares fixed `slice -j … -s … -l … -o …` options, runs with a constrained environment, applies a timeout and rejects malformed/missing G-code. For a limited multi-object test, it validates up to 12 uniquely named STL inputs and assigns `-eN` immediately before each model as required by CuraEngine's real CLI parser. The common worker container, not this Python module, remains responsible for OS isolation.

The offline test function intentionally accepts only a small list of scalar settings and rejects start/end machine script injection. This is not a general Cura quality/profile stack: inherited definition values, dynamic formula evaluation, extruder settings, meshes with Cura per-object modifier flags, adaptive layer painting and post-processing are **not** yet converted. `CURA_ENGINE_SEARCH_PATH` is assigned only from the administrator-managed resources directory. No network download, executable installation, profile selection or printer submission is exposed.

**Before enabling in service.py:** pin an official CuraEngine source/binary with reproducible or otherwise verified provenance and matching versioned Cura resources; bind runtime identity to the shared installer-owned engine store and authenticated worker registry; verify all inherited definitions and required extruder/material settings; test the real binary with single/multi-object and multi-extruder fixtures, G-code deposition/bounds, cancellation and failure modes; then integrate the output into the shared job lifecycle and preserve all current main branch guards. CI tests exercise this module with a mocked subprocess and must never be interpreted as a genuine Cura slice.

## Further development pass — official release, full ancestry, native resources and output checks

- Official stable **Cura 5.14.0** (5 November 2026) was located in `Ultimaker/Cura` releases with Linux x64 AppImage and a detached `.asc` signature. `slicer_cura_official_release.py` now restricts metadata selection to an exact stable tag plus correctly paired assets. This is only a source *candidate*: verify the actual signature against an audited UltiMaker public key, then hash the verified distribution, inspect its bundled CuraEngine and resources, and bind immutable per-version hashes through the installer before execution. A signature filename or GitHub asset ID alone does not authorize installation.
- Cura's official bed resources include `.3mf`, `.STL`, `.stl` and `.obj` meshes, including filenames with spaces (e.g. `Atom 3 bed.3mf`). Path validation now permits those safe basenames without allowing traversal. A version-matched resource manifest supports checked `images/` and `meshes/` bytes. Image normalization verifies a reviewed digest, decodes bounded PNG/JPEG inputs and re-encodes PNG without carrying source metadata. Full OBJ/3MF geometry rendering, attribution and API caching are still to be connected to the shared bed-artwork system.
- `slicer_cura_settings_preview.py` resolves only typed literal numeric and boolean setting candidates through inheritance and an exact-printer quality profile. **No Cura/Uranium expressions are evaluated**: formula values, scripts and unknown types remain unresolved, not silently substituted. Genuine slicing needs full, version-matched native setting resolution before a printer is approved.
- The offline worker now checks **every machine parent definition digest** across the inheritance chain and fails closed on cycles, missing entries and tampering. It is not enough to hash only a printer's leaf `.def.json`.
- `cura_gcode_audit.py` scans the entire bounded G-code file for valid motion and candidate positive XY extrusion rather than relying on a successful process exit or checking only the first 64 KiB. This structural audit is not a true toolpath/material, bounds or firmware safety verification.
- These additions are backed by focused automated tests and have intentionally **not** enabled Cura in the shared engine registry, installer, authenticated job service or UI.

### Remaining acceptance blockers

1. Verify official 5.14.0 package signature, inspect the packaged CuraEngine exact version/dependencies and create a reproducible, provenance-bound installer version manifest.
2. Produce a real single-model CuraEngine G-code fixture from matching installed definitions/qualities and audit deposition; extend to multiple models and extruders under real binary, including per-object modifiers.
3. Resolve the full Uranium/Cura expression and material stacks with normal type/range validation, not just the safe preview subset.
4. Wire versioned machine/material/quality import, native bed artwork including OBJ/3MF meshes, native engine management, the shared editor controls, job lifecycle and printer submission gate.
5. Qualify support modifiers, negative volumes, seam/support/colour painting, adaptive layers, prime towers and mixed-feature combinations independently. Preserve all fixes from main.

**CI passing means these foundation tests pass, not that Cura has been physically or natively proven.**

## Worker + resource qualification follow-up — 7 December 2026

The worker contract run from the previous pass reported a failing Cura G-code fixture: the audit recognised `G1` but omitted `G0` travel. This was repaired by correctly parsing `G0`, `G00`, `G1` and `G01` without accepting unrelated `G10` commands. A specific regression fixture now covers the distinction. No other existing-engine code was changed by this fix.

The isolated, **unexposed** worker runner now supports distinct extruder-setting scopes (e.g. independent verified hotend temperature overrides) before any model `-l` arguments. A staging-only `runtime-manifest.json` records the exact Cura release version, official source, expected executable hash, source printer definition hash and complete parent chain. Its reader rejects unexpected fields, path escapes, symlinks and source/tag mismatches. The manifest is not a substitute for installer-side authenticity or detached signature validation.

The opt-in `python3 -m slicer_worker.cura_acceptance --runtime /absolute/installed/version --scratch /absolute/fresh/scratch` command is an **operator-only** real native fixture entrypoint. It requires a previously reviewed and installed CuraEngine binary and matching resources, plus a validated `input.stl` in the scratch directory. It calls the existing bounded worker runner and reports apparent deposition from the G-code audit without enabling the normal HTTP slicing service. Both fixture invocation and manifest handling have mock-based contract tests. **No verified native CuraEngine binary was available in the current CI environment, so no real binary acceptance can be claimed.**

The machine catalogue also now has a separate readiness qualification for a contiguous set of actual native extruder definition files from the same verified release. This avoids silently treating a cross-brand printer as ready when only its outer machine definition exists. Cura definition JSON decoding additionally fails closed on duplicate object fields and nonfinite `NaN`/`Infinity` constants.

The existing shared `slicer_bed_artwork.py` pipeline is designed for hash-checked Orca-family/Prusa-style registered preset sources. Cura's `resources/images` and `resources/meshes` use a different layout and often 3MF/OBJ geometry; a dedicated Cura source adapter and normal preview caching/render integration must follow **after** a version-verified Cura source/asset identity exists. Do not treat the current standalone texture normalizer as shared artwork integration.

### Essential subsequent milestones
- Installer-side verification of upstream Cura AppImage detached signature against a separately trusted key, binding extracted CuraEngine binary/resources and hashes into the engine store
- A successfully executed real CuraEngine offline slice with real G-code/extrusion and machine bounds, then two-model/multi-extruder acceptance
- Version-scoped native expression/material/quality/variant settings resolution and actual printer profile import
- A Cura-specific shared artwork source adapter with provenance, caching and safe OBJ/3MF rendering
- Integration through authenticated worker service, library/editor and printer-submit gates; qualify all paint/modifier combinations without regressions

## Cura 5.14 painted-mesh and signature research (7 December 2026)

Official `Ultimaker/Cura` tag `5.14.0` includes a `PaintTool` with extruder, support and seam modes; the support paint mode is new in 5.14. The actual front-end stack is **not** represented by ordinary CuraEngine `-s` settings. `plugins/CuraEngineBackend/StartSliceJob.py` packages transformed mesh vertices, UV coordinates and `packTexture()` output into an **Arcus** scene message. `cura/Scene/SliceableObjectDecorator.py` encodes mode-to-bit-range mapping as a PNG `Description` JSON metadata field. The `plugins/PaintTool/MultiMaterialExtruderConverter.py` includes a 16-extruder colour-mapping bound. Native nonprinting modifier flags named in the front-end are `anti_overhang_mesh`, `infill_mesh` and `cutting_mesh`. This confirms actionable interoperability surfaces for MakerVault's existing colour/support/seam painting and modifiers, but the Arcus transport and texture semantics have **not** been qualified with real native G-code.

`slicer_cura_paint_texture.py` now inspects Cura's native packed PNG metadata offline with strict byte/pixel limits, three known channel names, valid bit ranges and non-overlapping intervals. It never executes/creates printer jobs, never converts MakerVault face masks or reorders bitmap channels. The native mapping matrix now records these verified candidate transport types; all remain `candidate`, not `verified`. Tests cover invalid mapping, overlap, oversized PNG headers and unknown channels. Subsequent integration must reproduce the real native UV unwrap and paint texture contract and independently audit actual per-region toolpaths for each mixed feature.

Official Cura's AppImage `.asc` detached signature verification now has a **candidate** installer-side mechanism in `slicer_worker/cura_signature.py`: it uses `gpgv` and an independently supplied trusted keyring and full fingerprint, refuses symlinks and malformed inputs, and only returns a distribution SHA-256 on exact signer validation. It is not yet plugged into an official release download or store installer. A local synthetic GPG test confirmed valid-signature acceptance and tampered-file rejection; this **does not** authenticate UltiMaker's actual release or establish its signing key identity. An old upstream discussion notes that identifying the correct signing key can be nontrivial; do not reuse GitHub's commit-signing key as if it signed the AppImage. The trusted signer must be independently confirmed for each supported release policy.

Reference source: `Ultimaker/Cura` at the `5.14.0` tag, especially `StartSliceJob.py`, `PaintTool/PaintView.py`, `PaintTool/PrepareTextureJob.py`, `PaintTool/MultiMaterialExtruderConverter.py` and `SliceableObjectDecorator.py`.

## Printer qualification, shared quality family and native materials (7 December 2026)

The official Cura 5.14 resources confirm that a machine can inherit a different `quality_definition` from a shared family. For example, `creality_ender3.def.json` inherits `creality_base` and declares `metadata.quality_definition = creality_base`. Strict leaf-only quality matching would incorrectly omit genuine cross-brand Cura profiles. `compatible_machine_quality_instances` now accepts the selected machine and its **explicitly declared ancestor quality definition only**, bound to a verified same-release definition chain. It rejects unrelated printers or counterfeit quality family references. The typed literal setting preview respects the same constraint. No formula evaluation or automated cross-printer substitution is performed.

`slicer_cura_qualification.py` provides a read-only, integrated candidate preflight: verify each resource file against the trusted release manifest; index machines, extruders and quality profiles; require a complete native extruder topology; select only explicit compatible quality instances; report resolved literal settings and unresolved expressions; and report which manifest-checked artwork resources exist. Missing texture/bed geometry results in a procedural MakerVault fallback signal. Its status remains `preview_only`, not a slicer capability or engine installation. No HTTP endpoint or printer submission is enabled.

Cura's official `fdm_materials` package (separate from Cura's source resources, assembled into release builds) uses `fdmmaterial` XML. Global material properties include filament diameter/density and temperature hints, while per-machine and per-hotend settings are tied to **exact** manufacturer, product and hotend identifiers. `slicer_cura_material_settings.py` now provides numeric, inert material suggestions with no expression execution, supports exact native machine/hotend overrides and rejects ambiguous selector matches. Material suggestions are visible separately from executable machine settings in the preflight; a generic UltiMaker 2.85 mm filament must not silently become a 1.75 mm Creality preset. Full Cura/Uranium material stack resolution and version-matched package acquisition remain outstanding.

For native bed artwork, the preflight now connects `images/` and `meshes/` resource digests to the selected machine. `slicer_cura_bed_geometry.py` performs bounded read-only inspection of official decorative STL, OBJ and 3MF models: it rejects unsupported paths, oversized files, corrupt ZIPs, extraction-expansion hazards, unsafe XML entities, non-finite mesh coordinates and invalid face indices. The only accepted 3MF asset is a bounded, single model part, and no member is extracted or executed. Hash correctness alone is not a reason to trust a mesh for rendering. **This is still not a complete native texture/3MF rendering and caching integration**; that work should connect the vetted resources to the shared `slicer_bed_artwork.py` renderer after normal engine/profile registration.

The Cura CLI/Arcus runtime remains unverified by real slicing in this PR. These tests are offline foundational contracts, not merge or feature-parity acceptance.

## Real signed Cura 5.14.0 runtime qualification and native feature evidence — December 7, 2026

The operator-only workflow `.github/workflows/cura-official-qualify.yml` has now authenticated the **actual** UltiMaker Cura 5.14.0 Linux x64 AppImage against its detached GPG signature. Maintainer-documented signing fingerprint: `1889EAED2DB93BF7DFFB3CA6C1A1B91069C4AF59`. AppImage SHA-256: `988a2a67cce7ee7b9b9a843aad65ec4754d2ceb0a72e70eeaf884b995b75990f`. CuraEngine executable SHA-256: `30e5f0270ce176e315cfef005614dee8515b9d4be576129de159bd4ea8acce21`. The distro is extracted only after signature validation.

The official binary has a relative ELF interpreter and bundles its own application libraries. The AppImage compatibility loader has insufficient glibc symbols for its CuraEngine on the hosted test environment. The verified solution is to launch CuraEngine through the worker OS's ELF loader (`/lib64/ld-linux-x86-64.so.2`) with an **exact hash-verified directory of the signed package application libraries**. `slicer_worker/cura_runtime_libraries.py`, `cura_manifest_builder.py`, `cura_runtime_manifest.py` and `cura_runner.py` implement the staging contract and verification. This is still test-only; it is not a general-purpose loader override, user URL, or integrated production installer.

Native CuraEngine CLI `--force-read-parent` before the official machine `-j` definition is required to recover non-leaf defaults (initial failure `roofing_layer_count`). The worker now loads inherited machine definitions, official extruder definitions, and explicitly scoped per-extruder/per-mesh settings. One signed installation can use distinct immutable `runtime-manifests/<machine>.json` files rather than copying a 371 MB AppImage for each printer. A real native engine was tested successfully as follows:

| Official Cura 5.14 definition/test | G-code bytes | Candidate extrusion moves | Evidence |
| --- | ---: | ---: | --- |
| `fdmprinter`, one object | 47,179 | 1,006 | Real G-code |
| `creality_ender3`, one object | 51,342 | 1,010 | Real G-code |
| `anycubic_kobra`, one object | 50,634 | 1,008 | Real G-code |
| `creality_ender3`, two separate objects | 108,118 | 2,021 | More deposition than one object |
| `ultimaker_s5`, two objects/two tools | 104,488 | 2,011 | Tool 0: 1,005, tool 1: 1,006 positive-E deposition moves, distinct XY bounds and T commands |
| `anycubic_kobra3v2_ACE_PRO`, four objects/four tools | 204,628 | 4,024 | Four distinct tool regions, tool 0: 1,006, tool 1: 1,005, tool 2: 1,007, tool 3: 1,006 positive-E deposition moves |

Actual `infill_sparse_density` and `wall_line_count` changes using the Ender-3 definition produced distinctly different native G-code hashes and deposition counts (combined minimal vs dense settings) and passed the same bounded audit. The operator-only acceptance command now exposes bounded `--layer-height`, `--infill-density`, `--wall-count` and `--supports` values. Independent per-control semantic validation and full setting-stack range/metadata resolution are **not** yet complete.

CuraEngine's actual per-mesh `-s` transport can accept restricted nonprinting roles. The bounded experimental worker option `mesh_settings` and operator-only `--mesh-role model_N.stl:cutting_mesh` demonstrated a partially overlapping native cutter in an Ender-3 software fixture: 72,583 bytes and 1,344 candidate extrusion moves, as compared with 51,342 bytes/1,010 for the plain one-object fixture and 108,118 bytes/2,021 for two independent objects. This supports native modifier CLI admission but **does not yet prove exact subtractive footprints**, multiple overlapping cutters or mixed support/infill modifiers. A footprint-level verified semantic test is required before lifting restrictions.

The `slicer_worker/cura_toolpath_audit.py` inspector differentiates actual positive-E XY deposition by native T tool (including relative/absolute positioning and extrusion), rather than assuming that requested extruder slots were used. Its output is verification evidence, not printer-safe G-code approval.

**Main branch synchronisation:** the development branch was merged normally with current `main` after GitHub showed 840 main-branch commits ahead of the original branch point. The clean merge brought the Cura PR to zero commits behind `main`; the temporary sync workflow was subsequently removed. Shared main fixes have precedence. Full current-main regression checks must pass before later merge consideration.

### Major remaining merge blockers

1. Integrate authenticated source, version discovery, asset signature/key policy and verified binary/library/resource manifests into the **existing MakerVault multi-version engine installer** and compatibility gate, preserving all existing engines.
2. Integrate Cura profile/material/quality/variant resolution and normal native printer profile discovery into the authenticated MakerVault API and UI, with robust Cura/Uranium expression, validation, and reviewed machine G-code handling.
3. Complete the Cura Arcus scene/UV painting adapter (colour, seam, support), true negative-volume/infill modifier semantics, variable layers, prime tower and mixed feature qualification; do not treat a single passing CLI native modifier probe as full feature parity.
4. Connect and cache versioned official bed art through MakerVault's shared artwork renderer, with safe mesh rendering/procedural fallback and provenance/attribution.
5. Integrate normal worker job scheduling, budget/admission, Library/editor controls and gated printer submission, with native G-code deposition/bounds and regression qualification. Hardware validation remains a later explicit step for available printers.

Cura remains **disabled** in the normal engine registry, installer, authenticated HTTP worker and UI; production slicing/printing has not been enabled.

## Authenticated installer staging and versioned native catalogue (7 December 2026)

The official Cura 5.14.0 package has now passed **two independent real-software qualification stages**: signature-verified CuraEngine execution, and the proposed installer-owned staging flow. The staging flow never trusts an AppImage filename or release tag alone. Exact stable official `Ultimaker/Cura` GitHub release API assets must have independently matching filenames, canonical publisher download URLs, sizes and SHA-256 digests for the AppImage **and** its detached `.asc`. The `slicer_worker/cura_installer_adapter.py` module reuses MakerVault's existing hardened installer GitHub metadata and downloader helpers, but is deliberately not registered in the shared public installer. It requires an independently provisioned signing keyring and verifies the full documented publisher fingerprint before extracting an executable. A changed signer fails closed.

The signed AppImage contains unrelated desktop assets and some symlinks leading outside its extracted root; copying that entire tree into the slicer worker would conflict with the existing fail-closed installer permissions. `slicer_worker/cura_official_stage.py` therefore stages **only** the verified native CuraEngine ELF, required hash-checked bundled libraries, and self-contained `share/cura/resources` native printer files. External symbolic links within selected resources are rejected; app UI components and their unrelated symlinks never enter the worker staging directory. The stage is a new, exclusive, nonactivated version directory, not a live engine installation. Verified source and staged binary hashes are checked separately.

Each staged version now contains `runtime-manifest.json` (engine, library and inherited-machine hashes), plus `resource-manifest.json`, a bounded index of approved native definitions, extruders, quality/variant instances, material XML and native bed artwork files. The index rejects unsafe paths and oversized optional content, records omitted assets, and binds every accepted file to SHA-256. This index is limited to the reviewed signed package, with no arbitrary URL, caller-supplied profile or executable expression evaluation.

**Real Cura 5.14.0 qualification:** the signed AppImage successfully produced a minimal runtime with a complete worker staging manifest and **10,141 eligible native resource entries**. The backend `slicer_cura_installed_catalogue.py` adapter consumed the exact signed index and verified **633 visible printer definitions**, **8,321 quality/variant instances**, and **281 material profiles**. Real Creality Ender-3 and Anycubic Kobra 3 v2 ACE Pro profiles resolved into their exact version-matched one- and four-extruder train definitions. The printer preview reports artwork source/fallback and may resolve only explicitly compatible quality files. All entries remain `preview_only`, not approved installed/printer-capable profiles.

**Production integration not yet enabled:** the trusted-keyring provisioning lifecycle, installed-version receipts, dynamic admission, renderer/cache delivery and authenticated worker/profile API still need reviewed changes. The full Cura/Uranium setting evaluator, bed artwork display, native Arcus paint-scene transport and safe job submission remain substantial outstanding feature-parity work. Do not advertise Cura as installable, add it to `engine_registry.SUPPORTED`, change `service.py` job decoding or allow printer submission until those gates exist.

**CI scope:** the Cura-only acquisition wrapper intentionally lives outside `slicer_worker/engine_installer_service.py`; that shared installer file was restored byte-for-byte to current `main`, avoiding unrelated expensive Orca/Bambu/Prusa native regressions on every Cura-only commit. Keep the existing shared mainstream tests for genuine shared-code changes and main/release qualification.

### Source-to-runtime provenance receipt

The official staging adapter now writes `source-receipt.json` after detached signature verification and creation of the two runtime/resource manifests. It records the exact source version, pinned signing fingerprint, AppImage and detached signature SHA-256, native executable/library/manifest hashes, and a deterministic digest of every resource-tree file (including non-indexed resources). The staging tree is still only a candidate.

The trusted installer/controller must retain the receipt SHA-256 independently of the staged tree, not calculate a new trusted digest from an untrusted installation. `verify_cura_source_receipt` verifies the selected version and entire staged snapshot against that digest. This detects a changed manifest, injected library, or modified/unindexed resource. The worker/installer storage must remain inaccessible to untrusted jobs; hashing is not an isolation boundary. This source evidence does not imply compatibility, printer admission, or feature parity.

The operator-only `slicer_worker.cura_runtime_qualification` command requires the source receipt digest before executing a fixed repository-owned tetrahedron. It creates its own temporary work directory, runs the existing restricted runner with a bounded timeout, requires real positive-E XY deposition only on T0, records the G-code and fixture SHA-256, removes its scratch output and rechecks the source-bound runtime. Its `baseline_qualified` report is candidate-only. CI now requires this check against the **minimal installer output**, not just the full extracted desktop distribution. Authentic native success for this new path must be confirmed by the targeted workflow.

Literal settings previews now follow Uranium 5.14.0's DefinitionContainer inheritance ordering for scalar properties: merge inherited settings and overrides separately, then apply the merged overrides. An inherited dynamic value is not discarded solely because a child overrides its default; partial child settings preserve inherited type information. Large/malformed numeric tokens remain unresolved. Native formula execution and the complete material/variant stack remain unimplemented.


### Installed candidate versioning and source sealing (7 December 2026)

The installer-owned `cura_version_store` now publishes a separately
qualified, receipt-bound version atomically and retains older versions without
silently selecting an active production engine. `cura_qualified_runner` is
an operator-only bridge from exact published versions to the real offline
CuraEngine runner, with independent source verification before **and after**
execution. The version inventory returns candidate-only states and refuses
corrupt qualification reports; the report fixture identity is pinned to the
repository-owned reference mesh.

Native per-tool temperature and retraction overrides now travel from logical
MakerVault material slots to CuraEngine's individual `-eN` settings contexts
in the offline runner. Strict bounds, duplicate indices, script injection and
mismatched tool counts are rejected before reading the runtime. These settings
still require full software compatibility testing for each printer/material
combination; this is not a production filament-profile importer.

Security review found that an optional `runtime-manifests/` directory was
allowlisted but not itself hash-bound by the signed source receipt. Per-printer
runtime contracts affect executable settings and must be treated as security-
relevant. The source receipt now binds the entire optional per-machine manifest
tree, or explicitly binds its absence. Source-sealed runtimes refuse later
in-place generation of mutable machine manifests. Future per-printer variants
must instead use a separate installer-managed and independently verified
qualification receipt, preserving the original signed package unchanged.

**Cura remains draft and disabled in public engine management, normal worker
HTTP slicing, production model editing and printer submission.**


### Candidate-only browser and native settings bridge (7 December 2026)

The installer exposes only authenticated, release-bound, **read-only** Cura
profile and artwork discovery. The normal MakerVault engine-management modal
now has a separate inspect-only view for qualified Cura candidates, searchable
by manufacturer, printer, quality/variant instance and material resource.
The backend checks all response identities and ownership, and retains an
explicit `execution_available=false` contract. Printer selections from this
browser are *not* imported or activated as slicer profiles. A selected machine
may show a canonical, hash-checked, re-encoded official PNG/JPEG bed texture;
otherwise the normal procedural bed representation remains available.

Cura 5.14 source definitions confirm native global setting keys for build-
plate adhesion (`adhesion_type`), fuzzy outer walls
(`magic_fuzzy_skin_enabled`), adaptive automatic layer heights
(`adaptive_layer_height_enabled` and bounded variation), and multi-tool
prime-tower controls (`prime_tower_enable` and coordinate settings).
These are now mapped through the operator-only offline CuraEngine candidate
CLI; per-material temperatures and retractions remain individually scoped to
native extruder settings. This is a **parameter mapping**, not proof that
native G-code reflects the request or that every combination is compatible.
Arbitrary variable-height painting, true per-face fuzzy/colour/support/seam
painting, geometry modifiers, prime-tower filament purge, and production
print submission still require real signed-binary fixture verification and
appropriate output audits before qualification.

The older manually reviewed source tree used in the initial direct AppImage
acceptance workflow retains its prebuilt read-only machine manifest behaviour.
The official *source-sealed* installer runtime now computes machine ancestry
from the authenticated native resource index in memory; neither flow may
silently mutate a sealed source receipt to admit a different printer.

## Managed preview downloads

On an opt-in Linux AMD64 staging deployment, a MakerVault administrator can
choose a recent stable UltiMaker Cura version (or enter an exact older tag) on
the Cura card in the existing Slicer Engine Manager. The list loads on request,
reuses the shared metadata cache, and only shows stable releases with both
expected Linux assets and digests. The installer independently resolves the
selected release again, fetches the official assets,
verifies its checksums and detached signature, and runs the native baseline
fixture before publishing that version for read-only profile and bed-art
preview. After downloading, extraction and baseline slicing inherit the
worker's outbound connection filter. Each version is stored separately. No Cura executable is bundled in
the MakerVault image, no shared engine activation identity is written, and
the version cannot be selected for slicing or printing.

To opt in, independently verify the [UltiMaker signing key fingerprint](https://github.com/Ultimaker/Cura/issues/14025) against
the pinned value in `slicer_worker/cura_provenance.py`, export its public
keyring, and bind-mount the **root-owned**, readable and non-writable-to-the-
installer file at `/etc/makervault/cura-official-signers.gpg:ro` in the
`makervault-slicer` service using a local Compose override. No key is fetched
from a release, and no UI or API request can override the signing key or
source URL. Keep the preview off on production servers while the normal
slice executor, active version management and feature qualification are
under development.


Verified with the official Cura 5.14.0 AppImage: the managed staging code
validated the release digest and signer, produced baseline extrusion G-code,
and published the candidate for printer and artwork queries. The installed
candidate also sliced a repository fixture offline with the exact Creality
Ender-3, Anycubic i3 Mega and UltiMaker 2 definitions. This is software
qualification only, not a full profile-stack, painting or printer-send test.

## Profile-bound offline slicing

The qualified worker can now load an exact official global process profile
and an exact signed material per native tool. It checks the printer's
resource lineage, tool indices, material diameter and the common bed target.
It maps a reviewed subset of process literals and uses bounded, recognized
Cura temperature expressions. The output report identifies the selected
resources by SHA-256 and lists process settings not mapped. Unsupported
expressions are not evaluated or silently inserted into a command.

For Cura 5.14.0 and its official Ender-3 definitions, test a copied
repository fixture in a new scratch directory without touching the worker
registry:

```bash
python3 -m slicer_worker.cura_qualified_runner \
  --store /opt/engine-store/cura-versions --version 5.14.0 \
  --scratch /absolute/private/fixture-scratch --machine creality_ender3 \
  --quality quality/creality/base/base_global_super.inst.cfg \
  --material 0:materials/eryone_pla.xml.fdm_material
```

The scratch directory must already contain `input.stl`. Use this only inside
the sandboxed qualification environment as the account that owns the preview
store. Do not submit the output to a printer. The fixture verifies that the
signed 0.12 mm Super and 0.32 mm Draft profiles produce different layer
counts, and the Eryone PLA selection produces the expected 195°C hotend and
60°C bed G-code. Cura's small-layer temperature is resolved from the signed
definition instead of falling back to its raw CLI default of zero. This is a
software fixture, not a claim of complete Uranium resolution or print safety.

MakerVault's shared G-code preview now reads Cura's native time and
filament-length headers and recognises its wall, skin and support labels
without changing the original toolpath or feature labels. The opt-in
Cura qualification workflow exercises the signed Ender-3 process/material
fixtures through both the full preview and exact-layer reader.

## Try the existing workbench's Cura preview on staging

With the signed keyring in place and matching app/worker builds from this
branch, set `MAKERVAULT_CURA_PREVIEW_SLICING=1` in staging's Compose
environment and recreate the two affected services. Select and download the
preview version in Engine Manager. If it was already present, selecting the
same version again verifies the existing bytes and grants the isolated worker
read-only access; it does not download or replace the installed version.

As a MakerVault administrator, select Cura in Workbench and open
**Profile management → Search official profiles**. Use the standard **Profile
type** selector to find the Printer / machine, Filament and Process profiles.
Use **Import profile** for each. They are retained privately in **Saved profiles**
with the signed release receipt; importing does not grant worker admission.
The engine itself resolves inherited resources from the installed signed version,
not from changes to a saved profile file.

In the editor use **Change profiles**, select the imported profiles and click
**Done**. The bed switches to the signed printer dimensions. Use normal **Slice**
for a queue-qualified configuration and reopen the output in the private Library.
Engine Installations only manages engines. Do not transmit the result to a printer
as part of this check. Prepared-only preview does not create a SliceJob. Normal queued slicing applies
the same live geometry and worker transfer budgets as other MakerVault engines;
the 8 MiB diagnostic preview cap is not applied to ordinary queued geometry.
Paint sidecars retain their separately validated format limits.

The prepared lane sends up to 12 owned STL instances with distinct geometry.
MakerVault bakes each model's current XY placement, rotation (including
tilt) and scale, then Cura applies its verified native origin. For this preview
the worker disables automatic recentering, sequential printing and additional
shrinkage compensation. The worker checks the signed rectangular build volume
and conservatively guards signed excluded areas before starting Cura. Only one
material and bed-resting models are admitted. Painting, modifier volumes,
elevation, custom object settings and purge towers are not silently discarded.
No preview produces a saveable G-code asset or triggers a printer. See Cura's
[MeshGroup placement source](https://github.com/Ultimaker/CuraEngine/blob/5.14.0/src/MeshGroup.cpp)
for the native centre-to-corner convention.

The Workbench shades the portion of each signed keep-out that intersects
the bed. These are the same conservative rectangles used by worker
admission, including excluded edge strips and clips. The overlay is not
bed artwork and does not alter model or prime-tower placement.

### Two-tool prepared plate

The opted-in staging Workbench can preview 1–12 separate STL instances
on one or both tools in the reviewed Cura 5.14.0 runtime for the
UltiMaker S3, S5, S7, S8, 3 or 3 Extended. For the S8, the worker resolves
the exact signed layer-height formula at 100% Z scaling, consistent with
preserving the prepared plate. It does not execute arbitrary formulas or
apply a second material shrinkage adjustment.
Choose a global quality and a material profile for each tool in the Engine
Manager. Both tools can use the same profile, for example for two colours
of PLA. Assign each model to T0 or T1 in Prepare and select **Slice Cura
preview**. Only the profiles for tools used by the plate reach CuraEngine.
A prime tower requires at least one model on each tool.
These tool choices do not change printer bay assignments.

The worker verifies the exact signed release and checks native outer-wall
deposition separately within each model's spatial envelope. Overlapping
envelopes are rejected before slicing. The audit and
viewer restore the signed nozzle offset (22 mm on the S series, 18 mm on the
UltiMaker 3 family) for model-space
coordinates without rewriting G-code. The native qualification workflow
checks each tool in isolation as well as mixed assignments with and without
a tower on all six printers, measures native 0.10 mm and 0.20 mm deposition layers on the S8,
and checks a twelve-model plate on the S5.
The two-tool path does not qualify supports, painting,
CFS/AMS/MMU routing or physical printing. No printable G-code leaves the
preview endpoint.

### Prime tower in the two-tool preview

For these signed two-tool Cura 5.14.0 profiles, turn on **Prime tower (Cura preview)**
in the shared Prepare workspace. Drag the marker or enter its X/Y position
using the existing tower controls. The marker reserves up to 40 mm square for
the signed 20 mm native tower and its optional base. The worker converts the
Workbench lower-left position to [Cura's native right/front anchor](https://github.com/Ultimaker/CuraEngine/blob/5.14.0/src/PrimeTower/PrimeTower.cpp).
It rejects a tower that overlaps model envelopes, excluded bed regions or bed
edges. After slicing it checks positive extrusion from both tools at the
requested native tower location and independently rechecks each model's wall
assignment. A missing or misplaced tower is an error, not a fallback to
tower-off. Settings are local to the Cura preview and do not alter the original
plate or any production profile. This does not qualify hardware printing.

### Negative volumes in prepared Cura previews

For the signed Cura 5.14.0 Ender-3 and Ender-3 V2 Neo profiles, the shared
Workbench can subtract up to two independent box or cylinder cutters from
one printable STL. Add them through **Add negative volume** in Prepare, then
position them in the model and use **Slice Cura preview**. The signed-bed
check rejects cutters that miss the printable model, extend beyond the
build volume, overlap excluded bed regions, or cover the entire model envelope.
Wall-count modifiers, unqualified cutter shapes, affected multi-model
plates and mixed painting/supports are not admitted on this path.

Do not map a negative volume to `cutting_mesh` alone. In [CuraEngine 5.14.0's
native carving code](https://github.com/Ultimaker/CuraEngine/blob/5.14.0/src/multiVolumes.cpp#L110-L236),
an extruder-tagged cutter becomes printable again after carving; a toolpath
can appear valid while refilling the void. On the qualified no-support path,
the worker keeps the same cutter nonprinting with the native
`anti_overhang_mesh` flag. Cutter geometry retains its Workbench orientation
and Z position and is never sent as an independent printable object.

`scripts/check_cura_negative_preview.py` checks the actual signed worker
preview, comparing layer deposition in rotated box and cylinder voids
against a baseline, both singly and together. It checks that deposition
remains above, below and outside each intended cut and that detached
volumes are rejected. This is staging-only evidence, not print admission.

### Regional infill modifier in prepared Cura previews

The same signed Ender-3 and Ender-3 V2 Neo profiles support one independent
box modifier with only a **Sparse infill density** override, on a single
printable STL with no other volume. The preview admits zero or 1–100 percent.
CuraEngine CLI needs explicit line spacing; the worker uses the signed
0.4 mm line width with two line families for grid and a single full-width
raster at 100%. The infill region does not introduce model walls or skin.
Cutter and infill mixes are covered below; mixes with painting remain unqualified. Regional wall loops
are disabled: the signed 5.14.0 wall-count probe changes the whole shell
when applied to the model, while the infill and cutting mesh roles both
add an unintended internal outer wall through the selected region. None
reproduces MakerVault's regional wall-loop control. The preview won't
silently substitute a different effect.

`scripts/check_cura_positive_modifier.py` verifies the signed worker preview
at 0, 10, 60 and 100 percent on both profiles. It compares the whole outer
and inner wall geometry and checks deposition in unchanged XY and Z control regions.

### Native brush-paint transport evidence

The earlier Arcus research is not a prerequisite for preview integration.
[CuraEngine 5.14.0's CLI mesh loader](https://github.com/Ultimaker/CuraEngine/blob/5.14.0/src/MeshGroup.cpp#L424-L570)
accepts a bounded binary STL, a matching `.uv` file (one pair of float32 UV
coordinates per triangle corner), and the adjacent packed RGB paint PNG.
The candidate MakerVault adapter uses the existing fingerprint-checked brush
splitter and the shared plate transform to regenerate those sidecars from
saved brush annotations. Cura-specific tool indices are resolved explicitly,
not inferred from display colour or printer bay.

Signed software witnesses checked colour deposition on opposite halves of
one placed S5 wall, support enforcement and blocking on an Ender-3
cantilever, and seam preference and avoidance on an Ender-3 solid. This
qualifies the native transport and candidate adapter only. The shared
Workbench request, worker admission, mixed-feature qualification and
fuzzy-skin paint remain unimplemented.

### Whole-object wall loops

Under **Print Settings → Whole-object settings**, choose 1–12 wall loops or
inherit the signed Cura profile independently for each prepared model. The
signed 5.14.0 single-tool path maps this directly to CuraEngine’s mesh-level
`wall_line_count` on the printable model. It adds no non-printing modifier
mesh and does not change the default of neighbouring models. Drafts and queued
jobs retain the ordered settings with the exact source receipt; private
Library output records them and remains independent of the installed runtime.

The initial scope is otherwise plain single-tool plates using the default
adhesion and support controls, including a qualified explicit nozzle. It
does not permit mixing the override with cutters, painted models, regional
modifiers or dual-tool plates. That is a qualification boundary rather than
a claim that every combination is incompatible. This is separate from
**regional wall loops**, where the tested native region roles altered
internal walls and are not offered.

### Whole-object sparse infill

On an otherwise plain plate, select a signed nozzle with qualified Cura
skin and infill formulas. In **Print Settings → Whole-object settings**,
leave sparse infill blank to inherit or choose zero, or 1–100%. This sets
sparse infill on the full printable model and can be combined with whole-object
wall loops. It preserves every other model's settings. The qualified signed graph
uses the nozzle's resolved infill line width, cubic at up to 50%, and lines above
50%, with its corresponding native line spacing. This does not turn a full model
into a regional modifier or change the plate-wide default. When the
nozzle's formula is not qualified for edits, the sparse infill field
is not offered; the verified plain slicing path remains available.

### Seam and support brushes in Workbench preview

On the signed Cura 5.14.0 Ender-3 and Ender-3 V2 Neo profiles, use the
shared **Seam paint** and **Support paint** tools on one saved STL, separately
or together, then choose **Slice Cura preview**. Other painting, modifiers
and per-object process overrides cannot be combined with these modes. The ordinary
Cura preview still handles unpainted plates as before.

Support enforcers work with automatic supports off. Enable **Generate
automatic supports as well** in Cura preview settings to use blockers
against automatic supports; the setting is local to the active preview
plate. The app loads a private paint asset tied to the source STL,
re-tessellates the brush regions, then sends bounded generated UV and PNG
sidecars to the worker. The worker checks each UV corner and the native
atlas before the signed slicer runs. No sidecar, printable G-code, job or
printer submission leaves this preview path.

The native regression moves seam starts to either side of the same
model and uses the same overhang to compare enforced, automatic and
blocked supports. With seam and support painted together, it also checks
that the seams move without altering the intended support paths, and that
painted blockers remove automatic supports without undoing the seam choice.
Colour and support paint can also be combined on the signed UltiMaker S5
under the conditions below. Colour with seam paint is not yet qualified.
Selective fuzzy painting remains unavailable for the native reasons below.

### Seam and support across separated models

Signed Cura 5.14.0 for the Creality Ender-3 and Ender-3 V2 Neo can preview,
save and queue up to 12 separated single-tool models on a plate with seam
paint, support paint, or both on the same model. Plain models can share
the plate. Automatic supports remain an explicit plate option. This path
does not qualify colour, fuzzy paint, layer bands, or modifiers on those
multi-model plates.

Each instance keeps its own mesh-bound mask even when several instances
use the same STL. An unpainted instance explicitly occupies its own slot in
the request, so its neighbour's sidecar cannot shift onto it. The worker
validates canonical UV/PNG pairs for each painted model, associates them
using the native mesh filename, and verifies walls in every separated
footprint. Jobs bind ordered prepared meshes and their individual paint
digests to the signed runtime. Existing two-model drafts retain the same
digest and can still be opened and sliced. The [seam](../../scripts/check_cura_multimodel_seam.py)
and [support/mixed](../../scripts/check_cura_multimodel_support.py) operator
probes cover two-model mask swaps. The native application regression adds
three- and twelve-model plates with paint, combined brushes and plain
neighbours, checking local toolpaths, normal job dispatch and Library
reopen. All output remains offline-only.

### Independently colour-painted S5 plates

On the signed UltiMaker S5 profile for Cura 5.14.0, up to twelve separated
models may each have one independent colour mask. Select the same signed
material profile for T0 and T1 and assign the swatches per instance. A movable prime
tower is optional on this signed profile; place it clear of all models and
bed exclusions. Keep modifiers off. T0
prints the base; each model must have painted T1 deposition. A shared
mesh asset or swatch number does not share the routing: the job freezes
the per-model masks, tool assignments and placement for the signed
runtime. The worker audits both tools on each footprint using signed
nozzle offsets before output enters the private Library. Larger jobs remain
subject to the existing face, geometry and time budgets, and the 4 MiB
Cura preview/queue G-code limit. Split a plate when the worker reports it
is too large; the size limit is not a native painting incompatibility.

The [operator probe](../../scripts/check_cura_multimodel_colour.py) checks
that swapping front/back masks moves T1 to the intended half of each
model, while T0 keeps the opposite unpainted region. With `--with-tower` it
also audits both tools in each requested tower footprint after moving the
tower. Use `--model-count 3` or `--model-count 12` to reproduce the larger
plates. The native app regression checks a pair at both tower positions,
a three-model plate without a tower, and a twelve-model plate with a
tower via authenticated preview, queue and private Library. It does not
qualify physical print submission or the colour-plus-seam combination below.

### S5 plates with colour and support paint and an optional prime tower

The same signed Cura 5.14 S5 profile accepts up to twelve separated models.
Each painted model has its own colour mask and an optional support brush
mask. Completely unpainted models may share either kind of painted plate
as T0 companions; on colour/support plates a companion can also have its
own support enforcer or blocker. Both kinds carry an empty swatch route;
only the support-painted companion has a native atlas. Both tools must
produce real outer walls on each colour-painted model; the worker rejects
T1 model deposition in a T0-only model's reserved region (shared
bed-adhesion skirts are separate).
At least one model must have support paint to use the support controls. Use
the same signed material on both tools and keep modifiers off. A movable
prime tower is optional on the qualified signed S5. T0 generates support;
the worker rejects support on T1 or in the tower reserve and independently
checks that both tools deposit in the tower. With or without automatic
supports, swapping enforcer/blocker masks moves supports between the
models without moving T1 off their painted walls. The signed tests covered
three and twelve models using native output from preview and queued jobs,
within the existing transport budgets. On mixed plates, manual supports
appear only where enforced. Enabling automatic supports also allows them
on colour-only and plain models; painted blockers still suppress them.
Colour+seam and firmware submission remain outside this qualification.

### S5 colour and seam: tested limitation

The [signed S5 probe](../../scripts/check_cura_colour_seam.py) paints T1
across both target walls, with no supports or tower, using the same
official PLA on both tools. Reversing the seam mask moved T0's wall starts
(94/98 front with the front mask, 98/98 back with the back mask). T1 kept
92/95 back starts in the colour-only control and with either mask, even
though it deposited on both target walls. The mode remains unavailable
on this tested profile: applying a seam to only one tool silently would
not preserve the edit. This is not an exclusion for every future Cura
release or profile. Colour-only, qualified colour-and-support and
colour with a prime tower remain available in their proven scopes.

### Why per-object layer bands remain unavailable in Cura

[CuraEngine 5.14.0 builds a shared layer schedule for a mesh group](https://github.com/Ultimaker/CuraEngine/blob/5.14.0/src/FffPolygonGenerator.cpp#L108-L143),
including its separate geometry-driven automatic adaptive mode. It does
not follow per-object layer bands on a simultaneously printed plate.
Do not translate MakerVault's band editor into the global adaptive switch.

The signed native probe `scripts/check_cura_layer_schedule.py` checks two
disjoint footprints. Conflicting mesh-local 0.12 mm and 0.28 mm settings
still produce the same 0.20 mm intervals on both objects. Switching on
Cura's automatic adaptive algorithm changes both schedules together,
including thinner layers on a straight model beside a sloped neighbour.

### Two-colour brush in prepared previews

Signed Cura 5.14.0 now previews colour paint on one saved, placed STL on
the UltiMaker S3, S5, S7, S8, 3 and 3 Extended. Select signed profiles for
both tools (the same PLA profile is valid for two colours), paint in the
shared Workbench, and assign the used swatches to the logical Cura tools.
T0 is the unpainted base and at least one painted region must use T1.
A swatch's display colour and any saved printer bay are not tool identities.

The signed worker checks the generated atlas, refuses out-of-range tool
ids and requires genuine model outer-wall deposition using both tools.
MakerVault restores the signed nozzle offsets before rendering the tool
paths. The signed regression moves T1 paint between opposite halves of a
translated wall and verifies that deposition moves with it. Mixed brush
modes, modifiers and printable output remain outside this preview.

### Prime tower with colour painting

The same six signed colour-brush profiles also support a user-positioned
prime tower. The worker reuses the verified native anchor and bed guards,
independently checks deposition by both tools in the tower footprint, and
keeps the colour-wall check in force. The signed colour fixture moves both
the painted half-wall and the tower and verifies each separately. The
ordinary print, save and submission paths stay gated.

### Colour with support painting on the UltiMaker S5

One saved STL on the signed S5 preview profile can carry both colour and
support paint. T0 prints the unpainted base and supports. For this
combination, select the same signed material profile for both tools. The
optional prime tower must clear the model and its generated supports.
This is qualified only on the reviewed signed S5 profile.
The signed regression compares colour-only, manual enforcer, automatic
support and painted blocker on the same ledge. It verifies T1 model
deposition stays in the painted region in all four cases.

### Why selective fuzzy-skin paint remains unavailable

[CuraEngine 5.14.0 applies fuzzy displacement to a mesh's outer paths](https://github.com/Ultimaker/CuraEngine/blob/5.14.0/src/FffPolygonGenerator.cpp#L1090-L1209)
without sampling paint regions. The signed native probe
`scripts/check_cura_fuzzy_modifier.py` compares the intended region with
unpainted walls and a nearby control model. Whole-object fuzzy roughens
unpainted walls. Infill-only modifiers leave the exterior smooth. An
extruder-tagged cutting mesh can roughen the targeted wall, but it adds a new
internal wall partition and is not equivalent to a surface-only brush.
Do not substitute any of these for a saved selective fuzzy mask.

## Opt-in Cura SliceJob and private Library

A second staging flag, `MAKERVAULT_CURA_OFFLINE_JOBS=1` on the app/queue
processes, enables **Slice** for prepared STL plates using the signed
5.14.0 Ender-3 or Ender-3 V2 Neo, including these printers' qualified
single-model cut and infill volumes. The signed-preview flag, approved worker
image and installer receipt are still required. An administrator chooses
an owned printer record for Library organisation; this is not a compatibility
approval for that device.

Slice creates an ordinary owner-bound draft and uses its normal start,
queue, completion, Library and G-code preview routes. The job binds the
qualified receipt and prepared source digests, and rechecks ownership,
profiles and geometry before native execution. Failed or replaced inputs
leave no Library output. For qualified modifier jobs, the draft stores the
canonical volume recipe and binds the prepared cutter meshes, infill mesh and
density to a digest. A changed volume cannot silently slice in place of the
original. Library metadata retains the volume recipe independently of the
engine installation. Qualified seam and support brushes, including the
combination on one saved STL, use the same opt-in queue on these two single-tool
profiles. The job carries a private paint asset reference and binds the
regenerated brush geometry, sidecars and automatic-support choice. It never
stores or accepts client-supplied native brush atlas bytes. The private Library keeps
the brush configuration alongside the audited G-code. The signed S5 can also queue qualified colour paint. It supports a moved
prime tower with colour alone, or with colour and support paint using the
same signed material on both tools. The app stores the native bytes
unchanged and applies signed nozzle offsets only when rendering. Unqualified
combinations remain unavailable. Cura job output is marked offline-only; the
shared printer transfer/start endpoint denies it even if job-linked metadata
was lost. No printer command is fired by generating or reopening a result.

The opted-in Django integration test can use
`MAKERVAULT_CURA_TEST_STORE` to run the signed binary through the
worker's real authenticated preview endpoint over loopback HTTP. The app also
gets the signed receipt and bed contract from the real installer profile handler
over a separate loopback listener with its own token. The fixtures open only the
read-only profile route and preview route, substitute the test addresses and
local UID/image approval, and check that the tokens are not interchangeable.
This verifies the normal job and Library path without claiming split-container
isolation, live staging, or physical-printer qualification.

## Combined negative cutters and infill

Signed Cura 5.14.0 on the Ender-3 and Ender-3 V2 Neo can combine one
regional box infill modifier with up to two qualified negative cutters on
one saved STL. The worker assigns the density only to the separate infill
mesh and keeps the cutters non-printing. Signed tests compare standalone
cuts to overlapping and disjoint combinations, including 0%, 80% and
100% densities: cavities stay empty, the intended infill changes and the
untouched witness is preserved. Signed queue-to-Library tests also compare
a cutter-only control to an overlapping cutter and 80% infill modifier
on both printers. Reopened private G-code retains the empty cavity and
changed local infill. Painted plates additionally require the corresponding
joint capability described below.

## Seam and support painting with one regional infill box

The signed Cura 5.14.0 Ender-3 and Ender-3 V2 Neo can combine seam paint on
one saved STL with one world-space box that overrides sparse infill density.
The Workbench supports this in the signed preview and in the opt-in normal
slice queue. The app binds the owned mask, prepared mesh, modifier geometry
and density to the same signed receipt; the worker accepts the separate
sidecar and infill mesh only for the qualified combination.

The native queue regression flips the seam, compares inherited infill to
0%, 80% and 100% overrides, checks an untouched interior region, and
reopens the private G-code. The verified case leaves shell/skin counts
unchanged and generates no support. A separate signed scope on the same
two profiles combines support paint with one regional infill box. It
preserves the exact support paths for a manual enforcer and an automatic
support control; a painted blocker still suppresses support.

A distinct signed scope on the same two profiles also allows seam and
support paint together with one infill box. It requires the joint capability
rather than inferring it from separate capabilities. Native queue and
Library tests compare inherited, 0% and 80% target infill; confirm the seam
follows the paint in both directions; and check that manual enforcer
toolpaths remain identical, automatic supports remain blocked by a painted
blocker, and neighbouring infill and shell counts stay unchanged. Other
mixes, including colour with infill and support or colour with negative
cutters, remain unavailable. Printer submission remains blocked.

## Seam painting with negative cutters

On the signed Cura 5.14 Ender-3 and Ender-3 V2 Neo, one seam-painted STL
can use the existing one- or two-cutter box/cylinder scope without other
modifiers. The app binds the owned brush mask, cutter geometry and signed
runtime receipt to the saved job. The native worker accepts this exact
single-tool combination and rejects support masks. The separate joint
capability below is required for additional infill.
The private Library retains both edits; the result is still offline-only.

Signed toolpath fixtures reverse seam paint while leaving the cutters
fixed. They check the outer-wall starts on the retained model through the
cut's Z range, absence of model deposition in the cut regions, and
remaining deposition at an untouched corner. The cases include a box
opening at an outer wall and a paired cylinder/box. The claim is that the
seam still follows painted surviving geometry, not that surfaces removed
by a cut retain paint.

### Seam painting, cutters and regional infill on the same plate

The same signed profiles expose one seam-painted STL, one or two existing
box/cylinder cutters and one infill box through a distinct preview and
private job scope. The joint capability is not inferred from the
individual features. A native regression crosses a cylinder with the
infill box: both cut witnesses remain free of model deposition while
0%/80% apply only in the intended region. The retained exterior follows
reversed seam paint and the jobs reopen in the private Library.

Support paint with cutters was probed separately and is not exposed.
On a signed cantilever fixture, Cura continued emitting support inside
the projected through-cut under a manually painted enforcer, although
the model deposition in the hole was correctly removed. A separate
cut in the stem kept the original overhang support unchanged with
manual paint but produced extra automatic support at the new cavity.
These are measured interactions in the tested build, not a claim
that all non-overlapping support/cutter configurations are impossible.

### S5 colour painting with a regional infill box: tested limitation

The [signed Cura 5.14 S5 probe](../../scripts/check_cura_colour_infill.py)
compares identical colour-painted cubes using the same signed PLA on
both tools and a single native T0 infill modifier. A box fully inside
the T0 region changed infill as expected at 0%, 60% and 100%. A box
crossing the T1-painted wall behaved differently: at 0% it retained
the original T1 infill inside the selected region, and the T1 exterior
shifted by about 0.42 mm, beyond the no-modifier repeat. Infill away
from the box or above it remained effectively unchanged.
Workbench preview and the queue therefore report the combination as
unqualified instead of silently dropping the edit. This evidence
does not rule out wholly T0 interior regions or other Cura versions.
Standard colour printing and the existing single-tool infill
combinations are unaffected.

## Dual-tool private Cura jobs on S5

The signed Cura 5.14.0 UltiMaker S5 is also qualified for the opt-in
plain-plate SliceJob path. Choose two signed material profiles (the same
profile may be used twice) and explicitly assign each saved STL to T0 or
T1. A movable prime tower is also available on the signed S5 when both
tools are used; the native worker independently verifies tower deposition.
Only the signed S5 has queued dual-tool painting; seam paint and modifiers remain single-tool in the queue.

The Library stores the exact audited native G-code and separately retains
the signed bed dimensions and nozzle offsets. Model positions are restored
in the shared visualiser, including reopen, precise layers and cached
progressive batches; the original source and its digest are unchanged.
These files remain owner-private and read-only, with printer upload and
print start blocked. The opted-in test covers signed Ender-3 and S5
two-model jobs, native routing, Library reopen and exact/cached layer paths
over loopback HTTP; it does not establish physical printer or staged deployment
qualification.

## Firmware-facing evidence and submission gate

The signed native workflow checks two placed models on Ender-3, Ender-3 V2 Neo
and S5 (the S5 fixture includes a prime tower). It inspects actual outer-wall
deposition against the Cura mesh comments, expected model envelopes and
tool identities. It also records the emitted flavour, target, native
startup codes and Griffin tool identifiers, independent of the renderer.

The Ender fixtures emit **Marlin** with `G28`; S5 emits **Griffin** with `G280`.
Each labels both meshes and deposits walls at their verified locations.
None of the fixtures emit firmware cancellation commands. The tested S5
output declares both print-core names as `unknown` and omits material
GUIDs.

The firmware report also separates executable startup and shutdown from
the actual first and last positive-extrusion XY moves. Signed Cura 5.14.0
Ender-3 and Ender-3 V2 Neo fixtures emit Marlin, home (`G28`) and positive
heater waits before deposition. The S5 emits Griffin and its native `G280`,
with waits for both tools and the bed. The last commanded bed and hot-end
targets are zero on all three; the report tracks explicit tool addresses
and tool changes, so a T0 command alone is not evidence that T1 was shut off.
The Enders emit motor release after deposition; the S5 fixture does not.

The report now also records the last explicit heater target at the first
deposition of each tool (and of the bed at the first deposition of the job).
An earlier positive wait does not carry over after a changed target, even
if a subsequent non-blocking command restores the original value. The
report does not infer physical temperatures from these commands.

The exact signed K1 Max fixture illustrates why this matters. It declares
`Marlin` and has positive heater waits, but then commands both targets to
zero before invoking `START_PRINT`, and invokes `END_PRINT` after deposition.
There is no direct homing command or executable object-cancellation command
in that file. The slicer cannot establish what the printer's macros do.
This is a native software witness for **K1 Max only** and is not evidence
for a K1, K2, or live printer submission.

Treat these as findings for the exact signed profile/output, not
a conclusion that the hardware, firmware or any adapter can (or cannot)
run every Cura file. The native CuraEngine header uses
[material GUID and print-core settings](https://github.com/Ultimaker/CuraEngine/blob/5.14.0/src/gcode_export/gcodeExport.cpp#L246-L255);
do not guess either from an arbitrary filename or extruder number.

[Cura mesh comments are not Marlin's cancellation commands](https://marlinfw.org/docs/gcode/M486.html)
or [Klipper exclude-object commands](https://www.klipper3d.org/Exclude_Object.html).
Before enabling a real transport, verify the exact printer/adapter/firmware
combination; verify object cancellation separately, including isolation of
the other object's paths and shared prime tower. Do not interchange
Marlin and Griffin files, strip native commands or claim firmware safety
based only on this report. Printer submission remains blocked.

The same targeted workflow runs the application queue and private Library
tests with the signed native worker over authenticated loopback HTTP. This
verifies the Cura path automatically without deploying or requiring hardware. The split
container, interactive desktop/mobile staging and physical firmware
checks remain separate.

### Runtime lifetime and removal integration

A normal Cura SliceJob records its exact installed version and signed source
receipt. Queue admission locks that version's database gate and checks the
receipt immediately before marking the job queued. Both queued and running jobs
from any account block removal of that version; draft and terminal jobs do not.
The installer selection is only a browser default and never rebinds a draft.

The internal manager controller calls
`core.slicer_cura_runtime.begin_cura_removal(version, receipt)` outside any
enclosing transaction, before installer IPC. It stores the exact installer
source receipt and token together in the durable fence (migration 0089).
`finish_cura_removal(version, token, receipt)` releases that exact operation
only after a definitive installer terminal result. A timeout or restart
retains the fence. Call `core.slicer_cura_removal.reconcile_version(version)`
to query status using the database's original receipt and token, never the
current inventory or browser-provided values. Reconciliation never retries
a mutation. A token-only legacy record stays fenced without polling an
unverified identity. The manager must not bypass this gate via generic uninstall.

Removal must also acquire the installer publication lock, then a nonblocking
exclusive `cura_runtime_lease` on the published directory, before validating
the expected receipt and atomically moving the exact directory out of the
published namespace. The isolated worker holds a shared lease from before
runtime verification through native execution and auditing; the native process
inherits it. Do not unlink or replace a published runtime without the exclusive
lease. If the lease is busy, report the conflict without changing the install
or selection. Uncertain results require reconciliation, not a lease timeout.

Keep recipes editable when a version is missing or its receipt changed. Require
reinstallation of the original qualified receipt or explicit profile reselection
and a new draft to slice. Keep all generated private Library files and saved
preview metadata independently of the runtime. Removal of the selected preview
version clears the default without choosing another version automatically.

### Save and reopen the active Cura plate

**Save active Cura draft** creates a new private owner-bound SliceJob with
the active plate name, prepared models, and any supported brush and modifier
settings. It does not enqueue a slice or run a printer command. The browser
sends the receipt it received when configuring the plate; the app rejects a
changed receipt instead of silently moving the draft to a replacement build.

Reopen the draft and explicitly choose its signed Cura profiles again.
Tool assignments restore by model instance, and saved paint routing and
tower placement restore only on the matching signed recipe and applicable
plate. Old drafts remain unchanged. This action saves only the active plate;
use **Save project (.3mf)** for a single editable project file.

### Save or slice all populated Cura plates

An approved signed recipe can **Save all Cura plates as drafts** or use
**Slice all plates**. Each populated plate keeps its own name, model
transforms, supported volumes and brush choices, and native tool assignments.
One authenticated request validates every plate before admitting any slice.
The jobs use the same signed source and removal fence and write one private
G-code result per plate. No printer action is granted.

If a plate fails ownership, placement or recipe checks, no batch drafts or
work are published. If the worker queue fails after accepting some jobs,
the Workbench explicitly reports the partial dispatch and the unstarted
entries remain drafts. Retry only from the saved entry after checking its
status; do not submit the whole batch again. This creates individual
drafts/slices, not a single portable project file.

### Save and open the whole Cura Workbench project

**Save project (.3mf)** and **Export Project (.3mf)** download a MakerVault
project without saving a SliceJob or running Cura. It contains every plate
(including empty plates), the active plate, source STL bytes, model instance
identities and transforms, paint layers, independent volumes and a record of
the selected Cura recipe. It is a MakerVault archive, not a Cura desktop
project or pre-sliced G-code. Portable source IDs are generated for the file;
physical printer/bay IDs and private stored paint references are excluded.

Opening the file creates private copies of embedded STL sources under the
importing account. Use **Choose signed Cura profiles** to explicitly
reselect a runtime and recipe. The file cannot select, install, activate or
call Cura. With the exact version, profile set and source receipt, the
Workbench restores each plate's logical model/swatches, automatic support
and prime-tower preferences where applicable. If the runtime is absent or
the source or profiles differ, geometry and edits stay available for
editing and re-export, but the saved recipe options do not silently bind
to a new selection. Normal owner, signed placement, combination and removal
checks still apply when independently requesting a slice.

### Desktop and mobile Workbench browser smoke

The loopback-only browser smoke runs the real Workbench and private Library
components with fixed API fixtures, at desktop and mobile viewport sizes.
It configures a Cura plate, saves and reopens its named private draft without
slicing, explicitly picks the signed version and profiles, uses **Slice**
and the normal job/start flow, then reopens the result in the Library. It checks that model placement and modifier identity are transmitted,
and that offline Cura results expose file actions but no printer controls.

Run from the repository checkout with Node and Chromium available:

```bash
cd frontend
npm install --no-audit --no-fund
tools_dir="$(mktemp -d)"
npm install --prefix "$tools_dir" --no-audit --no-fund playwright-core@1.65.2
node "$tools_dir/node_modules/playwright-core/cli.js" install chromium
MAKERVAULT_PLAYWRIGHT_MODULE="$tools_dir/node_modules/playwright-core/index.mjs" \
  node tests/browser/cura-workbench-smoke.mjs
```

If Chromium is already installed, skip the browser download and run with
`MAKERVAULT_CHROMIUM=/absolute/path/to/chromium`. The smoke runs a temporary
Vite server bound to loopback, does not sign in to a MakerVault installation,
and never invokes the installer, native worker or physical printer.

For signed software evidence, run the same desktop and mobile flow against
Django's isolated live test server, a read-only installer profile handler and
the authenticated native worker. The browser fixture mounts the production
Workbench and Library components and reads both the models and G-code list
from Django. For the signed Ender-3 fixture, the downloaded file preserves the
worker’s complete output after optional MakerVault thumbnail comments. Use a
**test-only** settings module and a pre-qualified, officially
signed Cura 5.14.0 store. From the repository root, with the test dependencies
and browser above installed:

```bash
test_dir="$(mktemp -d)"
cat > "$test_dir/cura_browser_settings.py" <<'PYTEST'
from pathlib import Path
from makervault.settings import *
# Keep HTTP requests on separate connections, rather than sharing one
# in-memory SQLite connection between the test and live-server threads.
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:",
                         "TEST": {"NAME": str(Path(__file__).with_name("test.sqlite3"))}}}
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
PYTEST
DJANGO_DEBUG=1 DJANGO_SETTINGS_MODULE=cura_browser_settings \
  PYTHONPATH=".:backend:$test_dir" \
  MAKERVAULT_STORAGE_KEY="$(python -c 'import secrets; print(secrets.token_hex(32))')" \
  MAKERVAULT_CURA_TEST_BROWSER=1 \
  MAKERVAULT_CURA_TEST_STORE=/absolute/path/to/cura-versions \
  MAKERVAULT_PLAYWRIGHT_MODULE="$tools_dir/node_modules/playwright-core/index.mjs" \
  python backend/manage.py test core.tests.test_slicer_cura_browser --noinput
```

This signed live smoke uses ephemeral accounts, an isolated database and
private media, and calls the real queue consumer in place of a broker. It is
not evidence for independently deployed containers, real mobile hardware,
broker delivery, or printer firmware.

For staging, record the exact app, installer and worker builds and signed
receipt. Repeat on a desktop browser and a real mobile browser using an owned
STL and printer record. Confirm **Slice**, queued/running/completed transition,
read-only Library reopen, exact-layer preview and download. Use a qualified
Ender modifier plate and a signed S5 colour/support plate with a prime tower
and the same signed material on both tools. On S5 confirm nozzle-correct
preview without rewriting stored G-code.
No upload or printer start is part of this check.


### Matched container queue and browser qualification

The signed qualification workflow runs matched-container tests in two
independent lanes, separate from the native CLI witnesses. The first
lane runs the dedicated queue check; the two lanes together run the full
desktop and mobile browser list. Each lane builds its own images and
stages the same signed 5.14.0 version. Run the entire test locally with
`bash scripts/check_cura_container_staging.sh /absolute/cura-versions`,
or pass `1` or `2` as the second argument for one shard. Use a disposable
Docker runner from the repository checkout. The script builds both candidate
images from that checkout and pins the app to the actual local worker
image ID. It starts a fresh internal network, PostgreSQL, Redis and the
production combined slicer with distinct worker and installer UIDs. The
installer UID checks and shares the verified candidate; the worker can
read but cannot write its runtime. The app never mounts the engine store.

The app image runs the normal authenticated SliceJob start and private
Library routes, with real broker delivery to its Celery task and the
actual authenticated installer/worker HTTP services. The fixtures audit
an Ender-3 cutter and regional infill and an S5 colour/support plate with
a movable prime tower. It checks downloaded bytes, exact-layer preview
and owner isolation.

The same stack then runs the live Chromium Workbench flow at desktop and
mobile viewport sizes. Chromium joins only the app container's network
namespace and uses its loopback Django test server; no ports are published.
Each viewport selects signed Ender profiles, saves and reopens a draft,
uses the normal queue over Redis, then reopens its native result in the
private Library. The isolated browser fixture checks that printer actions
are absent. This is browser coverage at both viewport sizes, not a test of
the production entrypoint, live release downloads, a physical mobile
device or printer submission.

### Signed runtime lifecycle acceptance

Use a disposable installer-owned store and isolated PostgreSQL test database,
never a production store. Record the exact branch SHA, signed source receipt,
installer/worker identities and native output audit. Enable removal only in
the isolated test processes. Exercise the authenticated administrator API and
installer IPC rather than calling retirement directly.

- Install and explicitly select the signed candidate. Verify native artwork
  or the procedural fallback and retain the exact version/receipt in a draft.
- Queue an owned signed Ender-3 job; verify removal conflicts before worker
  admission and while the worker is active. Separately hold a native runtime
  lease and verify installer busy without changing selection or inventory.
- Complete the job and save private G-code; record its byte digest and preview.
  Remove through the administrator API, verify terminal receipt, cleared
  selection, absent published runtime and unchanged unrelated versions.
- Reopen the draft and Library; verify unchanged G-code digest, ownership and
  preview, and refusal to slice with a missing runtime. Reinstall the exact
  signed receipt and explicitly select it; verify draft revalidation.
- Exercise lost acknowledgement and status-only reconciliation using the
  original persisted identity. Do not clear uncertain fences manually.
- For each additional native printer/nozzle/material/quality combination,
  record the exact signed selectors and actual native output audit. Catalogue
  visibility alone is not qualification; do not extrapolate to other models.

Keep printer submission blocked. Report failures and skipped cases separately.
Do not enable removal in deployment or merge based on synthetic fixtures alone.


#### Reproducing the isolated lifecycle test

The targeted Cura workflow starts an ephemeral PostgreSQL service and
downloads exact official Cura 5.13.0 and 5.14.0 asset pairs and release
metadata. It exports the independently pinned OpenPGP signer to a test
keyring. Run the same Django test against a disposable loopback PostgreSQL
database and a fresh loopback Redis database with
`MAKERVAULT_CURA_LIFECYCLE_FIXTURE` pointed at that offline mirror (release
JSON named by version, both official AppImages and signatures, and
`trusted.gpg`). Set `REDIS_URL` to the disposable broker. The test refuses
an already populated broker database or eager Celery execution. The fixture substitutes the host's trusted-keyring
provisioning and external download transport, not the size/hash/signature
checks, extraction, native baseline, authenticated installer routes or
PostgreSQL admission. The normal authenticated start request publishes to
Redis. A Celery consumer starts after the queued removal check, and the
test verifies running removal exclusion while the signed worker holds its
shared lease. The same test compares the private G-code, thumbnail and
exact-layer preview before and after removal. This is real broker delivery
with an embedded consumer and loopback service identities, not the
split-UID container arrangement, live release downloading, or physical
firmware.

Both versions use the common allow-listed Cura libraries. The installer
binds the separately bundled formulae engine when the official package
contains it (5.14 does; 5.13 does not). Neither version can activate any
production engine or submit G-code based on this test.

#### Cross-vendor software observations

`scripts/check_cura_native_profiles.py` verifies signed prepared-plate toolpaths
for Anycubic Kobra, Snapmaker 2.0 A250 and gCreate gMax 1.5+ across specific
PLA/ABS/PETG and layer-height pairs. Compare the stock-nozzle cube result
separately from profile binding: the gMax reports 0.50 mm in the signed
train. Resolving its source-bound shell-width aliases now produces a
matching 0.50 mm witness, without changing the 0.40 mm Kobra/A250 cases.
A stock witness is not qualification of selectable variants, materials
outside the tested pairs, or printer submission.

The signed artwork gate verifies authenticated native image bytes, bounded
PNG conversion and genuine procedural fallback on printers with no indexed
texture. A newly staged receipt is required to include artwork rejected by
the former source-size limit; existing signed stores are not re-indexed.
Renderer fallback evidence does not establish physical bed alignment.

#### Edited Workbench plates in the signed container regression

The matched-container gate preserves the basic desktop and mobile cases and
also runs two edited Workbench recipes using the normal APIs and real
Redis/Celery delivery:

- Desktop: split two models into separate plates, export and reimport the
  MakerVault 3MF project, reselect signed Cura profiles and slice all plates.
  Both jobs must complete against the same receipt with distinct private
  Library files and the original model instances, independent of which job
  finishes first.
- Mobile: save, reopen and slice one plate containing a plain model next to
  two separately seam-painted instances of the same STL. Keep per-instance
  brush references and the original source unmodified. Check the private
  native G-code download, thumbnail and Library preview.

A scenario counts only after its browser flow and Django ownership and
result assertions complete. This is a narrow software regression, not
physical-device, printer-submission, or additional brush compatibility
approval.

#### Resuming an existing private Cura draft

After reopening a saved Cura draft, **Reuse saved Cura profiles** rechecks
the original version and machine against the installer. It restores the
stored process and material selectors only if the signed source receipt,
tool count and private queue admission still match. It does not install,
activate, switch or start an engine job. If the runtime was removed or
its receipt changed, the button leaves the models, volumes and paint
intact and directs the user to explicitly choose compatible profiles.
Normal queue admission rechecks the receipt when a slice is requested.

#### Hosted qualification with an immutable browser checkout

The Chromium fixture uses Vite's runtime config loader so that neither
the fixture nor Vite needs write access to checked-out source files.
Vite's dependency cache is still disposable. Native queue/Library and
signed artwork/fallback have separate bounded steps and logs: a slow
queue cannot silently skip artwork, and neither step relaxes the native
per-request deadlines or permits skipped signed tests.

#### Cross-manufacturer firmware-facing witnesses

The signed Cura 5.14.0 firmware report now includes two placed models in
each of four exact additional fixtures: Anycubic Kobra PLA and ABS,
Snapmaker A250 PETG, and gCreate gMax 1.5 Plus PLA. It binds the quality
and material resource paths and hashes to the report. All four emit
Marlin with `G28`, retain both native mesh identifiers at the expected
locations, and emit tool and bed shutdown commands after the relevant
deposition. The Kobra fixtures report hotend/bed waits of 200/60 °C and
230/80 °C; the A250 reports 215/70 °C and no final motor-release command.
The tested gMax sequence has a 200 °C hotend wait but no positive blocking
bed wait before deposition. These are fixture observations, not
recommended settings or compatibility decisions for those printers.

A tool's shutdown is compared with its own last XY deposition. The S5
switches its second heater off after that tool finishes but before the
first tool's final output. A previous zero target without a later shutdown
does not count; comments and firmware cancellation labels remain distinct.
Printer upload and print start are still blocked.

#### Cross-brand negative cutters and regional infill

The exact signed Cura 5.14.0 build exposes the existing one-model
negative cutter and regional infill controls for Anycubic Kobra, Snapmaker
A250 and Creality K1 Max in addition to the Ender-3 and Ender-3 V2 Neo.
The checked recipes use their signed stock profiles: Kobra PLA, A250 fast
PLA and K1 Max Super Quality with Eryone PLA. These checks cover standalone
rotated cutters, 0/10/60/100% regional infill, and both disjoint and
overlapping cutter/infill combinations, using one or two cutters. The
reopened private output checks the cavity and target region against an
untouched infill region. The 100% overlap witness compares against the
same printer's 80% witness, rather than assuming that different layer
heights create the same absolute toolpath length.

This does not qualify these modifiers with painting, multiple models,
arbitrary regional settings, or dual-tool jobs. It is not approval to
stand in a K1 Max profile for a K1 or K2. Hardware and direct submission
remain separate and off until qualified.

#### Rounded, tapered and hollow negative cutters

For the signed Cura 5.14.0 one-model cutter profiles, Workbench now
offers sphere, cone, disc and torus in addition to box and cylinder.
Each remains an independent non-printing Cura cutting mesh. The native
witnesses use placed and rotated primitives alone and in pairs on the
Ender-3, Ender-3 V2 Neo, Kobra, A250 and K1 Max. They check removal in
the intended cross-section, intact deposition above and below it, and
preservation of the island inside a torus. The private SliceJob path
saves and reopens the curved-cavity toolpaths and cutter recipe.

One regional box infill modifier may also be combined with the two
cutters on the same signed profiles. Overlapping sphere/cone and
disc/torus pairs are checked at 0%, 80% and 100%: no deposition inside
the cavities, increasing infill beside them, unchanged infill outside
the modifier, and a retained torus island. Workbench and SliceJob use
the separate signed `rounded_cutters_infill` capability. Responses
without it still allow only boxes and cylinders with regional infill.

For the signed Ender-3 and Ender-3 V2 Neo recipes, seam-only painting
also works with the rounded shapes via the distinct `rounded_seam_cutters`
capability. The private SliceJob witness reverses the paint from left
to right on both shape pairs, measures the exterior starts through the
cutting span, confirms empty cavities and the island inside the torus,
then reopens the owner-only Library output. Straight cutters still use
the legacy seam capability.

One box infill region can also be combined with seam and rounded
cutters on these same two signed recipes. This uses the independent
`rounded_seam_cutters_infill` capability. Signed queue/Library tests
reverse the seam at 80%, check empty cavities at 0%, 80% and 100%,
and compare extrusion inside and outside the region against inherited
infill. The disc fixture retains Cura's native 0% boundary transition
at Z=2.64 mm: two paths from outside the modifier are unchanged from
the unpainted control. The sphere/cone fixture has no paths in the
0% witness. G-code is not edited to hide the native transition.
Support or colour painting with rounded cutters, and their
use on multiple models or dual tools, remain unqualified.

The larger mesh budget is bounded to 1,024 triangles per qualified
cutter; the infill mesh, unqualified painted requests and overall
request budget keep their existing limits. Printer upload and start
remain disabled.

#### Single-tool seam and support on additional signed profiles

Cura 5.14.0 standalone painting now admits Anycubic Kobra, Snapmaker
2.0 A250 and Creality K1 Max as well as the two Ender profiles. The
native fixtures use Kobra PLA, A250 fast PLA and K1 Max Super Quality
with Eryone PLA. They reverse a painted seam, compare manual and
automatic support against a blocker on the actual overhang, and check
that reversing the seam on a combined plate does not move the support
paths. Layer-count checks reflect the signed 0.20, 0.24 and 0.12 mm
recipes rather than requiring the Ender layer count on every printer.
Owner-bound SliceJobs save and reopen the same paint recipe and native
preview in the private Library.

This standalone evidence does not qualify additional material or nozzle
variants, painting with modifiers, or multi-model brushes on those printers. K1 Max is a
separate signed machine and not a substitute for K1 or K2. No printer
transfer or starting is enabled by this evidence.

#### Single-model painting with regional infill across signed profiles

On signed Cura 5.14.0, one regional box infill modifier can be used with
seam paint, support paint, or both together on the Anycubic Kobra,
Snapmaker 2.0 A250, and Creality K1 Max as well as the two Ender profiles.
The new composition witnesses use the official Kobra 0.20 mm PLA
process and generic PLA, A250 0.24 mm Fast and generic PLA, and K1 Max
0.12 mm Super Quality with Eryone PLA. The painted cube changes seam
side at the same density. The cantilever checks manual support, automatic
support and a blocker on the actual overhang.

The owner-bound job tests compare inherited, 0%, and 80% regional infill
with unchanged adjacent infill and support toolpaths. The seam-only cube
also compares 100% and reverses both seam sides at 80%. The private
Library reopens the native preview and exact paint, region and signed
receipt; the transient preview does not create a Library asset.

The worker advertises these compositions independently from cutter/paint
and multi-model brushes. The test applies only to the exact named
profiles and does not qualify those other combinations, other nozzle
variants, or sending G-code to a printer. K1 Max is not a substitute for
K1 or K2.

#### Signed non-default nozzle: offline extrusion and auxiliary geometry

The isolated signed Cura 5.14.0 worker resolves the exact Ender-3
0.4 and 0.6 mm nozzle resources with matching PLA tool qualities,
the Standard global process and generic 1.75 mm PLA. The tool quality
contributes compatibility metadata, not arbitrary setting overrides.
The bounded runner binds the verified nozzle, shell, skin and infill
widths to T0 and implements the matching signed formula for sparse
infill pattern, spacing and layer thickness.

The same 20 mm cube gives exterior centreline spans of 19.60 and
19.40 mm respectively. Model walls and sparse infill both use 0.20 mm
layers. Long positive-extrusion skin and infill paths independently
measure 0.40 and 0.60 mm equivalent width. Native skin spacing is
0.40 and 0.60 mm, and cubic infill tracks are 6.00 and 9.00 mm apart
at the same signed nominal 20% density. An unmodified legacy CLI
control still produces its fallback grid with 2.00 mm spacing; it
is not the reference for the two explicitly bound cubic profiles
and is not changed by this pass. The signed source receipt and
selected resource hashes remain in the operator report.

On an unpainted cantilever, normal zigzag supports are confined to the
overhang. Their equivalent extrusion widths are 0.40/0.60 mm, with
native 2.00/3.00 mm spacing at the same signed nominal 20% setting.
The separate support roof has matching equivalent widths on four
0.20 mm layers from Z=7.20–7.80 mm. A support-only brim remains
under the overhang when model adhesion is off. Turning supports off
produces neither support infill nor roof nor support brim.

The signed default skirt uses three first-layer tracks around the
same cube with a 10 mm nominal gap and a three-layer skirt height.
Selecting brim yields 20/14 touching first-layer tracks, with
0.40/0.60 mm equivalent widths, 0.398/0.600 mm spacing and 7.974/8.400 mm outer
centreline offsets from the outer wall. The control with both supports
and adhesion off has no auxiliary paths. These tests qualify normal
support and skirt/brim/none separately for this exact offline stack;
not trees, rafts, or arbitrary combinations with painting or modifiers.

Wrong or incomplete selectors, arbitrary layer overrides and legacy
preview scopes still reject nozzle settings. The new bounded worker
scope accepts both signed selectors for one or two prepared, unedited
models, with the pinned installer receipt and the same verified runtime
lease used for standard Cura jobs. The response reports both exact
signed resource digests, the nozzle diameter and the result's G-code digest.
No generic supports, adhesion, brushes, modifiers or tool overrides are
accepted through this nozzle scope.

The real authenticated loopback worker retained a cube at the requested
X=155.5, Y=83.5 mm (rather than moving it to the plate centre). Its
positive-extrusion paths measured 0.40/0.60 mm skin and infill widths,
0.40/0.60 mm skin pitch and 6.00/9.00 mm sparse infill pitch on both signed
variants. A separate legacy request still produced its normal output.
Cura may clip a generated skirt to the bed edge even when the model fits.
The worker checks skirt bead clearance against the signed printable area
and refuses both this condition and a skirt in a signed exclusion strip.

The normal opt-in, owner-bound SliceJob API now accepts this narrow signed
nozzle recipe. The application authenticates the installed variant and tool
quality with the installer and requires the draft's selected receipt to match.
It records both selectors and hashes, the signed nozzle diameter and the
prepared geometry digest. Queue admission rechecks the recipe under the
existing runtime fence. Execution compares the worker's verified provenance
against the installer, and private Library save checks the job again under
its row lock. The result preserves both signed resource digests and the
native G-code hash separately from any added thumbnail comments.

Both signed Ender-3 nozzle jobs completed and reopened by their owner even
without a live installer connection, keeping the actual native paths at
their requested position. A model that fit but generated an unsafe skirt
failed without an output. Changed recipes, ownership violations and runtime
leases do not trigger fallback.

Workbench can request candidate nozzle options with a POST to
`/api/printing/slicer/cura-preview/nozzles/` using the selected version,
machine, quality, material and source receipt. The installer advertises
only recipes in the native qualification table that it can still bind
to the exact signed files. An unmatched stack returns an empty list;
a stale receipt or an unverifiable signed resource fails closed.
The prepared preview POST accepts that same source receipt and the two
option selectors on one or two owned, unedited models. It returns a
visualisation and the verified nozzle identity, never G-code or a job.
Both options have also been exercised via this authenticated application
route against the signed runtime.

Portable projects preserve both signed selector paths as advisory data.
The normal Workbench offers only the verified nozzle options for the
exact selected signed profile stack. Choosing an option carries both
selectors through preview, saving and slicing; a changed source cannot
silently fall back. Signed draft resume rechecks both resource hashes
and the original receipt before enabling slicing. Selecting the default
profile explicitly retains the older Cura feature paths. The new
explicit options are qualified for up to two unpainted models per plate
without modifiers or added supports. On a two-model plate, the native
worker audits T0 outer walls against each named prepared model and verifies
that the generated skirt stays inside the signed printable area. Both
nozzles have independent width, spacing and position witnesses on each
body through the authenticated worker and private Library.

A separate signed nozzle seam scope qualifies MakerVault seam painting
on one model, without added supports or modifiers. With the same
off-centre cube, the left mask moved 49 of 50 (0.4 mm) and 48 of 50
(0.6 mm) seam starts to the left. A right mask and the unpainted
control retained 50 right-hand starts. The variants kept their source
receipt and selector digests, 0.20 mm layers, native widths and skirt
placement. Workbench saves and reopens the exact signed nozzle and brush
recipe; support, fuzzy and colour paint and modifier compositions are
not admitted through this seam scope.

A separate support-paint scope on the same signed recipe handles one model
with either an enforcer or a blocker and the existing automatic-support
switch. On a prepared cantilever, paint-only enforcement reproduced the
same native supports as the automatic control. Painting a blocker on the
overhang returned identical bytes to the supports-off slice. Positive-E
support tracks were confined beneath the overhang at 2.00/3.00 mm pitch
and measured 0.40/0.60 mm equivalent width; the support roof retained
four 0.20 mm layers. Model walls, thickness and the signed skirt remained
intact. The worker also checks support deposition and the skirt against
the signed bed edges and exclusion areas.

A third, distinct nozzle brush scope qualifies one model with seam and
support paint together on the same signed Cura 5.14.0 Ender-3 PLA Standard
0.4/0.6 mm recipes. The native cantilever retained all sixty 0.20 mm
layers. Mirrored seam masks moved 58 of 60 and 56 of 60 starts to the left,
respectively, versus zero in both the opposite-mask and support-only
controls. Either mask preserved the exact deposited support geometry for
painted enforcers and for automatic supports (966/84 and 963/56 body/roof
moves), while overhang blockers removed all support deposition with
either seam mask. Checked through authenticated worker preview and normal
owner-bound SliceJobs with original G-code in the private Library.
This does not qualify other paint types, multi-model paint, extra modifiers
or global adhesion overrides on these explicit nozzles. No printer
submission or hardware qualification is granted.


#### Prepared plain-plate automatic supports and model adhesion

A separate authenticated plate-controls scope adds normal automatic
supports and Cura's own Skirt, Brim and None choices on one unpainted,
unmodified model using either of the signed Ender-3 0.4/0.6 mm nozzle
recipes above. Official native Cura, not a geometric workaround,
generates and combines the paths. Workbench and private SliceJobs retain
the choices with the selected nozzle; portable recipes keep them as
advisory settings until the exact signed source is selected again.
Cura's separate first-layer support brim can remain even with model
adhesion set to None. Supports turned on need not generate supports
when a model has no qualifying overhang.

On a cube and a prepared cantilever, native Skirt used three tracks on
three layers and native Brim surrounded the model on the first layer
(20/14 tracks at 0.40/0.60 mm). With normal supports, the cantilever's
roof retained four 0.20 mm layers. Setting model adhesion to None left
only a separate brim below the supports (40/28 extrusion moves); turning
both off removed all those paths. All six support/adhesion combinations
on each fixture and each signed nozzle were checked for actual deposition.
All original plain and painted scopes retain their own behavior. This does
not qualify automatic supports/adhesion with paint, more than one model,
other modifiers, trees, rafts or physical printer submission.

#### Signed normal supports and adhesion on a plain two-model plate

The same plate-controls contract now accepts two plain, separated models
on both signed nozzle recipes. The acceptance fixture pairs a cantilever
with a cube elsewhere on the bed. It inspects each model's named T0 outer
walls and 0.20 mm layer sequence, and verifies that only the cantilever
has deposited normal supports. Cura's Skirt is one outline around the
plate's first-layer footprints, not one outline per mesh; its three
tracks extend to both outer ends and surround the supports when active.
Brim follows each model base on layer one. None removes model adhesion
but preserves the separately generated support brim when needed. With
both controls off neither auxiliary feature deposits. The worker still
rejects an auxiliary path crossing the signed printable area; the native
control places one otherwise-fitting body too close to the edge.

Immediate preview and owner-bound SliceJobs keep both model identities,
material/nozzle receipt and selected plate options. Workbench restores
them to the same models and the same freshly verified signed recipe.
Painted plates and modifiers do not silently reuse this plain-plate
scope. No printer submission is granted.

#### Native model brim and no adhesion with a signed seam mask

One seam-painted prepared model using the signed Ender-3 Cura 5.14.0
0.4/0.6 mm PLA Standard nozzle selections can choose native Brim or None.
The default Skirt uses the existing seam scope; the explicit choices use
a separate authenticated worker and SliceJob scope. An exact seam-only atlas
is required and the worker checks real auxiliary and wall deposition.
The original seam recipe, selected adhesion and signed source survive
preview, Workbench draft reopen, owner-bound SliceJob and Library save.
G-code toolpaths are not rewritten.

Mirrored masks on the off-centre cube steered 49/50 seam starts left on
0.4 mm and 48/50 on 0.6 mm for all three adhesion choices. Opposite and
unpainted controls stayed 50/50 right. For each adhesion choice the
measured deposited adhesion geometry was identical across the masks
and no support paths were emitted. Brim had 20/14 native first-layer
tracks, Skirt had three tracks over three layers, and None had no
adhesion tracks. The named wall bounds, 0.20 mm layer schedule, surface
widths and regional pitch stayed consistent. Support-paint and compound
adhesion combinations beyond this scope still need native evidence;
printer submission remains disabled.

#### Cross-printer nozzles: Artillery Sidewinder X1 and Sovol SV06

Nozzle compatibility is a property of the selected signed printer,
variant, material and process. These two printer families now join
the existing qualified Ender-3 nozzle recipes. On Cura 5.14.0 the
installer joins each printer's signed nozzle definition to the signed
tool-quality metadata for the selected family, nozzle name, Generic
PLA and Standard quality. The separately measured 0.4/0.6 mm evidence
opens these recipes on plain one- or two-model plates only. Catalogue
variants without that evidence are not substituted or enabled. This
does not equate interchangeable nozzles with independent toolheads.

The worker uses the selected printer's actual expression branch rather
than copying Ender-3 widths or infill. Artillery measured 0.44/0.66 mm
skin and infill lines, cubic pitch 6.60/9.90 mm and three walls. Sovol
measured 0.40/0.60 mm, line pitch 2.67/4.00 mm and two walls; the actual
final infill-to-roof transition at Z=9.00 mm deposited narrower lines
(0.24/0.36 mm) and was measured separately from regular sparse infill.
Both produced fifty layers at 0.20 mm and retained each requested
model centre, default native skirt, verified nozzle and quality hashes
and original G-code. Workbench preserves the nozzle and signed source
through draft reopen, owner-bound slicing and a private Library file.

Painted models, modifiers and explicit support/adhesion changes are
not qualified on these new nozzle recipes yet. The prior Ender-3
scopes retain their capabilities and no other printer is silently used.
Neither printer is qualified for submission by this change.

#### Signed compatibility versus execution qualification

Workbench lists explicit signed nozzle/material/quality ties separately
from the combinations it can currently slice. The compatibility lookup
uses exact single-train printer, nozzle and signed quality family
relationships, matching material identity (including verified Generic
diameter siblings where applicable), filament diameter and explicit
hardware compatibility declarations. Neither filenames suggesting a size
nor a catalogue match alone grant execution. No explicit match is not a
claim that Cura cannot support the combination through some other
precedence or fallback that MakerVault has not implemented.

For the witnessed Cura 5.14.0 native engine, plain Generic 1.75 mm PLA
plates use a bounded settings rule instead of requiring a tuple in a
per-printer or per-diameter list. The verified rules check nozzle value,
exact signed tool-quality match, native wall and surface expressions,
model transforms, dimensions, adhesion and actual G-code. Representative
Artillery, Sovol and Creality slices exercise the covered branches, while
compatible profiles outside those rules remain visible as catalogue-only.
Ender-3 advanced capabilities retain their separate exact qualifications;
discovering a nozzle cannot grant painting, support overrides or printer
submission. Workbench resume still requires the original receipt, profile
selectors and signed hashes. A newly signed release may expose the same
catalogue without becoming executable under prior native evidence.

Material-bound global qualities can be recognised too, provided the
signed material matches both that global declaration and each matching tool
quality. For example, Dagoma Sigma Pro's signed Generic PLA Normal quality
lists Brass and Steel at both 0.4 and 0.8 mm, while its Fine quality lists
only the two 0.4 mm nozzles. Their distinct authored names remain visible
even when diameters coincide. These matches are catalogue-only; the
plain executor still requires an independent global quality and no recipe,
job or printer admission is inferred from recognition.

#### Signed CI evidence is split by boundary

The signed runtime and matched-container checks run separately from the
full authenticated Django queue and Library replay. Each job prepares an
independent, signature-verified official runtime and provenance-bound
baseline through the same staging action. The lifecycle job still runs
independently with PostgreSQL and Redis. Native and matched-browser evidence
remains in the qualification report; the application-qualification artifact
carries the signed receipt digest and queue/Library logs. A pass in one job
does not waive a failure or timeout in another.

### Nested signed material/nozzle quality resources

Cura can put tool qualities under four subdirectories of `quality/` for
manufacturer, model, material and nozzle. The signed installer index, profile
catalogue and selector now use the same depth bound for that resource class.
Other resource depths, file counts, sizes, signature, hash and runtime checks
are unchanged. Installed indexes and receipts are immutable: an older index
continues to work with the profiles it already contains and does not acquire
these paths until the release is staged again through the normal signed
installer lifecycle. No file is trusted merely because it exists on disk.

Signed Cura 5.14.0 Centauri Carbon catalogue checks distinguish PLA and PETG
0.4/0.6 mm and TPU 0.4 mm at 0.24 mm layer height. The selected 0.20 mm PETG
quality exposes only the authored 0.4 mm option. These are **catalogue matches**,
not CuraEngine execution or printer submission approval. The signed tool
quality settings remain subject to the existing execution qualification.

#### Support paint and combined seam/support with model Brim or None

The shared Cura Workbench now offers native Brim and None for a qualified
single-model support-painted plate, whether or not it carries a seam mask.
The default Skirt path is unchanged. The normal queue and draft resume
preserve the exact brush mode, automatic-support switch, signed nozzle
recipe and adhesion; each worker scope checks its atlas matches its mode.
No profile or printer submission new eligibility is implied.

A representative signed cantilever checks actual support geometry and
four interface layers with a painted enforcer, first-layer Brim, no model
adhesion where requested, and combined seam placement. Cura can still
generate a separate support brim with model adhesion set to None; the
fixture checks that it lies under the overhang, not around the model foot.
A combined seam/support blocker with None and automatic supports enabled
must leave no support or adhesion paths while keeping the painted seam.
This is capability-based evidence, not a printer/nozzle permutation matrix.

#### Regional sparse infill uses the selected native primitive

The signed Cura regional infill capability now accepts the same closed
box, cylinder, disc, sphere, cone and torus shapes as the Workbench editor.
The shape is passed as a non-printing infill mesh, not its bounding box.
The signed bed capability identifies the exact shapes; an older bed
response remains box-only. One editable sparse-infill volume still uses
the existing placement, overlap, brush and negative-cutter rules.
Regional wall-count overrides are not mapped to this control.

Signed reference tests check 0% and 100% infill and untouched regions on
one representative plate for all six distinct shapes. The sphere's tapered
upper region, cone taper and torus hole remain distinct from neighboring
affected areas. All 800 exterior/interior wall segments remain unchanged.
A torus also survives the normal authenticated queue and private Library
reopen with its hole preserved; a painted cylinder case checks the existing
seam/support workflow. Geometry remains within a separate 1,024-triangle
infill budget and the shared total model-byte and triangle bounds.

#### Whole-object settings and normal automatic supports

On plain single-tool plates with an explicit signed nozzle and the
reviewed normal-support graph, each model can inherit the plate's setting,
enable automatic supports, or turn them off. This changes the native
`support_enable` setting on that printable mesh, not an auxiliary support
volume. It works with plate-level Skirt, Brim or None and with the
already-qualified whole-model wall count and sparse infill. The model
order and explicit On/Off values are bound to the signed preview receipt,
saved in Workbench drafts and revalidated by the queued job; private
Library G-code preserves the selected controls without rewriting it.

An authenticated two-cantilever witness checks actual support extrusion:
plate off and one model on, plate on and one model off, and inherited
supports with Brim plus wall/infill overrides on just one object. The
unchanged model's walls are compared against the stock slice. One
additional preview checks that object support, walls and density can
share the same Cura mesh context. This does not qualify tree supports,
raft, combinations with painting or regional tools, or printer submission.

#### Native external fuzzy skin for a whole object

A plain single-tool plate with a qualified explicit signed nozzle can
texture the external walls of one model while leaving a companion smooth.
This is the native per-mesh fuzzy skin switch with outside-only enabled,
using Cura's 0.30 mm displacement and 0.80 mm point spacing. Workbench's
whole-object settings are separate from the selective fuzzy brush; the
brush remains unavailable. The signed geometry audit allows the known
texture displacement only on that model's outer walls and continues
checking signed bed edges and exclusions for each textured wall path.

A representative signed hollow model checks that the exterior actually
becomes textured, that the four walls of the hole retain their contour,
and that the companion's wall toolpaths do not change. Off and External
are preserved through the owner-bound queue and private Library. The
mobile draft witness also restores fuzzy skin alongside the existing
per-model walls, infill and supports. This does not qualify hole-only,
custom texture styles, or selective painting.

#### Automatic adaptive layers for the entire Cura plate

A plain single-tool plate with an explicit qualified signed nozzle can
opt in to Cura's native, geometry-driven layer schedule. The toggle is
off by default and belongs to the plate. Its symmetric variation stays
within 0.04 mm to 80% of that nozzle diameter, with up to 0.08 mm each
side of the selected quality's nominal height in native 0.01 mm steps.
The app does not accept custom overrides of the variation or transform
MakerVault's explicit per-model layer bands into a different feature.

The same signed receipt and requested switch are checked in Workbench
preview, private drafts, the owner-bound queue and Library. Portable
project archives keep the toggle as advisory intent; only the exact
reselected signed recipe restores it. A signed taper and straight
companion share the same deposited Z heights in both fixed and adaptive
modes. In the reference run the slope used 0.19 mm increments and the
straight region reached 0.28 mm, versus a fixed 0.20 mm schedule. A mobile
Workbench witness edits, restores and slices the separate adaptive
setting. This does not enable printer submission or local layer bands.

#### Native Cura tree support structure

Plain single-tool plates on the reviewed explicit signed nozzle graph
can select Normal or Tree as a plate-wide support structure. It is
independent of the automatic support switch: an individual model can
still inherit, force supports on, or turn them off. Supports on a plate
need not deposit on a model with no qualifying overhang. Normal remains
the default. The worker validates the signed tree settings and resolves
the branch angle, tip width, roof and rest preference; arbitrary support
settings are not accepted. The same signed deposition audit checks
support tool and clearances against the bed and exclusions.

The representative signed two-cantilever witness keeps one model's
supports off while the other receives the selected structure. It checks
actual support paths and roof on multiple layers, distinct native branch
paths, and the unchanged model walls. The inverse preview verifies a
local support override can request trees while global supports are off.
Workbench draft, owner-bound queue, private Library and portable
recipe keep the structure. This does not enable trees with selective
paint, dual-tool plates, or physical printer submission.

#### Native Cura raft adhesion

Plain, single-tool Workbench plates on the reviewed signed explicit-nozzle
stack can choose Cura's actual Raft alongside Skirt, Brim and None. The
version-bound worker derives raft width, spacing, thickness, margins, air
gap and first-layer overlap from the reviewed signed settings. It verifies
the separate raft layers beneath the model, their signed bed/exclusion
clearance and increasing model wall heights. Cura uses support labels for
the raft and for real supports deposited in the air gap above it; negative
layer numbers alone do not exempt those real supports from the support
switch. The Workbench, private drafts, portable recipes, owner-bound
queue and private Library preserve the option. Existing paint adhesion
remains Brim or None; no admission was changed for painted, legacy,
or dual-tool plates. Printer submission remains blocked.

In the signed Cura 5.14.0, 0.4 mm cantilever witness, None starts model
walls at 0.20 mm. Raft deposits at 0.24/0.54/0.74/0.94 mm and raises the
first wall to 1.44 mm without moving its XY geometry. Normal/Tree support
can additionally deposit above the raft. The reviewed overlap matters:
the standalone default lowered the second model layer below the first;
the derived 0.15 mm overlap restores the increasing native schedule.

#### Native support placement: Everywhere or On build plate only

On the reviewed signed explicit-nozzle single-tool Workbench route, choose
which surfaces automatic supports may start on, independently of whether
global or per-model supports are enabled and whether the structure is
Normal or Tree. Everywhere is unchanged for existing plates and drafts.
On build plate only binds Cura's native `support_type=buildplate` in both
scene and tool scope, sets the signed model landing gap to zero for this
mode, and derives the tree resting preference from that same placement.
There is no pass that clips generated supports or substitutes paint
blockers. Private drafts, owner-bound queue jobs, portable recipes and
Library output metadata retain the choice. The existing native bed,
exclusion and tool audits still apply.

A signed sealed-cavity and outdoor-cantilever witness has both a shelf
where Everywhere can deposit supports and a second overhang reachable
directly from the bed. On build plate only removes support paths from the
sealed cavity, retains bed-facing support and preserves the model walls in
both Normal and Tree. An open shelf is not a valid negative control for
Tree: real bed-rooted branches can reach around it. Painted placement
semantics and other signed profile families are not broadened by this
change. No firmware or printer submission is qualified here.

### Signed support-paint and cutter boundaries

The isolated operator fixture `scripts/check_cura_support_cutter.py` compares spatial
deposition on Cura 5.14.0 using the actual signed Ender-3 and Ender-3 V2 Neo profiles,
Workbench-prepared support atlases and the existing native nonprinting cutter role:

- With a manual enforcer on a cantilever, a disjoint stem cutter removes all model
  deposition in the clipped cavity witness (over 434 mm of original extrusion path)
  and preserves every painted support segment (1,666/1,667 respectively).
- Moving the cutter to the painted edge of the Ender-3 cantilever still clears the
  model deposition, but changes 25 support segments. This is not evidence that
  overlapping cuts preserve the same painted support behaviour.
- With automatic supports on and a painted blocker above the cantilever, the blocker
  still leaves the original overhang free of support. The new stem cavity itself
  receives 392 support segments on each default profile. Signed 0.4 and 0.6 mm
  explicit-nozzle recipes produced 208 and 184 support segments, again only inside
  the cut cavity. No model extrusion remains in the cavity. Automatic blockers are
  qualified separately from manual enforcers.

The separate `manual_support_cutter` capability enables one native negative box and
manual enforcer paint on the signed witness profiles. Both preview and normal SliceJob
require automatic supports off, no blockers, and no regional infill or other paint
mode. The baked cutter must be outside the painted surface's XY columns, including
under the surface. A rejected case says what to change rather than dropping an edit.
With `auto_blocker_cutter` or `auto_enforcer_cutter`, the same disjoint
box is available when the user explicitly enables automatic supports and uses one
paint polarity. MakerVault validates the owned atlas to select its separate
preview and immutable SliceJob scope; the worker checks that exact polarity
again. No supports are implicitly enabled. All previously painted supports on
the signed enforcer witnesses remain at the same coordinates, and new supports
are confined to the new cavity. The Workbench explains that Cura may generate
support in that cavity, but does not restore model material. Mixed polarity
remains unavailable with the box: on the tested explicit nozzles, opposite
brush roles on adjacent faces changed supports outside the cavity.

All three scopes use either the qualified default recipe or a fully qualified
signed explicit nozzle and tool quality (not a plain-only nozzle option). The explicit
route independently matches the source receipt and retains the signed nozzle,
mesh, atlas and cutter provenance in drafts and private Library output. Signed
Ender-3 generic PLA Standard 0.4 and 0.6 mm operator fixtures retain all painted
support paths while clearing the cut. The 0.6 mm case also goes through the
authenticated preview and queue with draft and Library reopen. Additional cutter
shapes need separate evidence. None of these paths qualify
printer submission.

#### Disjoint cylinder with support painting

The same manual-enforcer, automatic-enforcer and automatic-blocker scopes also
accept the shared Workbench's negative cylinder, using the signed qualification
for those existing scopes. Only one box or cylinder is admitted. The app
builds the stock closed mesh; the worker checks the bounded triangle format,
repeats the all-facet XY bounds check against the actual painted columns and
validates placement. No second cutter, overlap, mixed polarity or infill
modifier is added by this change.

The signed cantilever witness measures a rectangular core *inside* the
elliptical cavity, rather than treating the cylinder's enclosing rectangle
as empty. It requires zero model deposition in that core, retains existing
painted support paths, and checks that new automatic support stays in the
cavity region. Separate authenticated tests run the normal SliceJob and reopen
the private Library. This does not enable printer submission.

### Independent Cura standby temperatures

On the qualified signed Cura 5.14.0 UltiMaker S5, the shared Workbench offers
optional absolute parked-nozzle temperatures for T0 and T1. Both native tools
must be in use. A blank value retains the existing Cura Engine default, and
each override must not exceed that tool’s signed material print target. Both
tool-heater definitions, the approved runtime receipt, and the signed material
selection are checked before slicing. The value follows the owner-bound draft,
portable project, normal SliceJob and private Library. It is not a printer
submission qualification.

Signed native controls exercised tool assignments with a native tower and
colour painting without a tower. Changing one parked temperature did not
change the other heater command schedule, active waits or bed temperature;
both tools still deposited on their intended paths. A short idle interval
does not have to reach the requested target. Do not treat this as shared
MakerVault standby-offset, manual preheat timing, or shared-heater support.
The native Cura ooze shield prints an extra shell and is not enabled in place
of those controls.

### Spiral vase with a native continuous outer wall

Spiral vase is an explicit plain, single-model, single-tool option. It binds a
qualified signed Cura nozzle and quality, resolves the native solid-bottom
layer counts, and lets Cura produce the rising outer wall with no top or sparse
infill. It does not overwrite other plate or object options; select the default
skirt and clear conflicting edits to use it.

The worker checks actual G-code before it returns preview or a queued result.
It requires bottom skin and connected, ascending outer-wall deposition on
consecutive layers, not just a matching setting. Cura 5.14 can spiralize one
component of an STL while printing another component with ordinary planar
walls; the signed integration fixture rejects that output even when the two
components are in one file. It leaves no G-code in the private Library. The
choice is receipt-bound in a standard SliceJob/draft and portable Workbench
metadata; importing metadata alone does not select an engine or queue a slice.
Printer submission is not enabled by this feature.
