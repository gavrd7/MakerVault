# Anycubic Slicer Next integration qualification

## Current distribution and native permission policy — 6 December 2026

The project now supports reviewed community AppImages as a distinct, fixed-digest
fallback to the publisher's official Ubuntu DEB. Only explicitly pinned exact
release assets enter the installer catalogue; no new release or changed checksum
is automatically approved. The worker re-verifies both native executable and
bundled libraries/profiles/artwork. Installed versions remain independently
selectable and aren't silently overwritten or downgraded.

Both repositories' version 2.0.0.5 native payloads matched across 2,374 files;
MineTech13 2.0.0.7 passed static inspection and independent CLI/G-code research.
Neither result is publisher signature verification. A new source-specific
`anycubic-community-native-review.json` provides per-feature evidence for
explicit native-suite promotion, not automatic runtime or physical approval.
The previously inherited 2.0.0.7 version-only feature bypass has been removed.
Advanced or broken capabilities remain per-ELF gated, and printer/ACE hardware
verification remains issue #37.

Earlier sections below preserve historical research and vendor-only assumptions
as the record of how the integration progressed; where they conflict with this
section, refer to [the current community distribution policy](anycubic-community-distribution.md).


## Full logical palette and alternate native purge research (5 December 2026)

PR #227 remains draft; offline qualification is not physical ACE or printer
submission approval. The original checksum-pinned 2.0.0.7 research ELF now
also completes **every count 9–16**, with the prime tower enabled and disabled,
through the same private process-matrix and material-preset adapter. Every
fixture model has 1,430 source-local positive moves with its assigned tool and
zero incorrect-tool moves. The test plate uses four rows of independently
assigned models. The original 5–8 fixture positions are unchanged.

The official artifact now requires all 24 count/tower legs for 5–16. A
separate `full_material_gcode` exact-binary receipt covers 9–16; an older
`expanded_material_gcode` receipt alone never grants more than eight.
Backend planning, shared 3MF preparation, source-local G-code auditing, worker
admission and editor readiness all support up to sixteen independently
assigned plain models only after both expanded receipts. Existing engine
limits are unchanged. Painted, layered or modifier combinations over four
tools and physical daisy-chain routing have not been verified.

### A native route for manual purge, not yet production admission

The original stock machine's `purge_in_prime_tower=0` ignores the manual
matrix. The alternate research route uses the built-in
`purge_in_prime_tower=1` option and the genuine
`printer_flush_multiplier` machine key, explicitly matching the multiplier
in the process. Setting only the process multiplier still emitted the stock
0.7 multiplier. The experiment uses private profile copies, the original
filament change macro and unchanged native G-code; no custom toolchange
commands, firmware settings or profile persistence.

With a separate 60 mm wide tower at (120,20), two independent model tools,
and no purge into support, measured moving positive E **tagged as native
prime tower** excludes model extrusion, stationary unretraction and commented
commands. Each leg has 43 changes of each direction; each individual native
purge must be within 10% (minimum 5 mm³) of its effective request, and the
directional differential must also pass:

| Requested T0→T1 / T1→T0 (mm³) | Multiplier | Result |
| --- | --- | --- |
| 80 / 80 | 1 | both pass |
| 260 / 80 | 1 | both pass |
| 80 / 260 | 1 | both pass |
| 160 / 160 | 0.5 | both pass (effective 80) |
| 160 / 160 | 1.5 | both pass (effective 240) |
| 80 / 80 | 0.5 | fail (effective 40) |

For the 80/80 baseline the moving positive-E means are approximately
78.55 mm³ per change in each direction. Raising either cell to 260 produces
approximately 257.34 mm³ in that direction; the unchanged reverse remains
within tolerance. The 40 mm³ counterexample means unrestricted overrides,
a multiplier-only path at arbitrary volumes, and alternative tower sizes
cannot yet be approved. The alternate results are retained separately in
the extended official/offline diagnostic artifact; they do not replace
the stock-mode failure or grant the production flush capability. A
source-local per-job audit and an explicit user-visible choice of purge
mechanism are still needed before using this alternative on actual jobs.

### Distinct layer schedules and shared prime tower

The public vendor source at
[Print.cpp, validation](https://github.com/ANYCUBIC-3D/AnycubicSlicerNext/blob/6103ed8b511609658d00d0538cc7f0609cdb57da/src/libslic3r/Print.cpp#L1228-L1277)
explicitly rejects different base and variable layer profiles when a shared
prime tower is enabled. This matches native code 205 on the independently
painted two-model fixture. The otherwise identical tower-off and matching
schedule tower-on variants remain the verified paths. A configuration
cannot preserve two incompatible schedules by silently substituting one
common profile or bypassing native validation; a vendor executable that
accepts that exact combination is needed. The official test remains a
merge blocker, not a success inferred from the tower-off variant.


## Expanded logical-tool crash correction (5 December 2026)

**PR #227 remains draft.** The previous five/eight-tool crash has a
reproducible MakerVault-side correction, not a patch to the vendor binary.
Upstream [PrintConfig.cpp](https://github.com/ANYCUBIC-3D/AnycubicSlicerNext/blob/6103ed8b511609658d00d0538cc7f0609cdb57da/src/libslic3r/PrintConfig.cpp)
declares a 4×4 default flush matrix (zero diagonal, 280 mm³ otherwise).
[Native G-code generation](https://github.com/ANYCUBIC-3D/AnycubicSlicerNext/blob/6103ed8b511609658d00d0538cc7f0609cdb57da/src/libslic3r/GCode.cpp)
indexes that matrix using the actual previous/next extruder IDs. The native
2.0.0.7 research executable crashed with five logical tools regardless of
tower setting. Embedding a larger matrix only in project metadata still
crashed, whereas supplying the correctly dimensioned matrix in the
temporary **process preset** resolved the crash with the original vendor ELF.

The worker now expands the native default into an N×N matrix for five to
eight independently assigned Kobra X tools, only in private job scratch.
It refuses a non-default/custom input matrix, preserves the saved process,
and gives private material preset copies unique logical identities so that
repeated material names cannot collapse the CLI palette. Selected colour
values from either native colour field are preserved; missing colours are
not fabricated. No machine macro or emitted G-code is rewritten.

Checksum-pinned research runtime 2.0.0.7: all eight final adapter test legs
(5, 6, 7 and 8 tools, tower enabled and disabled) completed, with 1,430
positive model-local moves for every assigned tool and zero incorrect-tool
moves. The final fixture used repeated original native preset names and
selected default filament colours, exercising the same normalization as the
managed worker. The local research run bypassed only the unavailable
virtual-display wrapper; official CI retains the actual headless runtime
wrapper. This is offline software evidence, **not official package approval**.

The official suite now includes an independent expanded-material outcome
and retains each count/tower leg. The backend, editor and worker permit
five-to-eight-tool **plain model** jobs only after this new feature is
reviewed for the exact active official executable hash, including version
2.0.0.7. Legacy receipts do not grant it. Painted, layered, modifier and
per-object process combinations above four tools are not inferred; counts
above eight and physical ACE routing remain unverified. Backend G-code
storage still requires the source-local exclusive-material audit.

### Manual flushing and full offline readiness

The new asymmetric native A/B changes just one ordered cell from 80 to
260 mm³ while retaining its reverse and other inputs. Two independently
assigned models generated 43 T0→T1 and 43 T1→T0 transitions. In all three
runs the measured positive-E totals were respectively 176.8291 mm and
211.3407 mm, unchanged when either matrix entry was raised. The original
Kobra X 2.0.0.7 change-filament macro calculates a flush length but
the corresponding extrusion commands are commented out; native tool
changes may rely on firmware behaviour. Older public source also substitutes
a fixed prime volume for non-BBL towers when purge-in-tower is disabled.
Neither establishes actual user-requested purge volume. Do not uncomment or
rewrite the machine macro, promote an alternate machine preset, or claim
printed purge fidelity. A safe vendor-supported path remains necessary.

The manual official-DEB workflow now returns failure unless all tested
offline feature and effect suites, expanded-tool legs and multiplier
comparison pass. It still writes independently observed review evidence,
separate from the full offline-readiness artifact; neither authorizes
physical submission. Passing the baseline alone is no longer a green
full-acceptance result. Source-local two-model support now has its own exact-binary independent
A/B receipt, required by the backend, editor and worker rather than
inferred from version-only or single-model support evidence. Official
qualification of that combination remains necessary, as do the previously failing mixed-feature legs,
manual directional flushing, and genuine official DEB provenance and
execution. Physical printer testing stays in issue #37.

## Software acceptance and deferred physical validation (5 December 2026)

The project owner has no Anycubic printer or ACE feeder. **Software
acceptance is the merge gate** for this engine: review the exact official
vendor executable, native CLI/G-code, source-local colour deposition,
seam/support/fuzzy/layer A/B effects, modifier combinations and shared
regression CI. Physical Kobra X/ACE routing and printer-submission tests
are follow-up items under [hardware issue #37](https://github.com/gavrd7/MakerVault/issues/37),
not a prerequisite for merging offline slicer software. Printer upload/start
must remain independently blocked until implemented and physically verified.

Native painted colour, seam, support, fuzzy and variable-layer tools have
software evidence on the 2.0.0.7 research runtime, including four logical
tools, one-model combined masks, and two-model seam/fuzzy/layer combinations.
These successes do not qualify arbitrary untested combinations or turn the
community research executable into an approved official binary. The two-model four-tool painted support A/B experiment now passes on the
research runtime ([run 47514321240](https://github.com/gavrd7/MakerVault/actions/runs/47514321240)):
neither mask (0, 0 mm), first only (5103.89, 0 mm), second only
(0, 5103.89 mm), and both (5103.89, 5103.89 mm) of underside deposited
path length, with the four assigned model-wall colours retained. The
full combined-feature report now requires this independent result, four
complete two-model colour/layer/tower legs, and all constituent effects.
A failed individual effect yields a failed combined receipt instead of a
contradictory report. A source-local production adapter now admits only 2.0.0.7 two-model
manual enforcer plates with two disjoint logical tools per model, upright
unscaled source transforms and one bounded horizontal support region per
marked model. The
worker verifies the actual four-tool 3MF, native manual support process
and absence of unreviewed combinations. The backend requires tagged moving
support extrusion beneath the marked source columns, no support in the
unmarked neighbour, and both assigned wall tools per model before storing
output. The official publisher-binary qualification gate is unchanged. The distinct-layer
schedule with tower enabled still fails native validation 205.

For future official versions, the editor capability endpoint now reports
**each painted feature from its own exact-binary native receipt** rather
than treating baseline native 3MF qualification as proof for every paint
channel. The backend and worker independently check requested features.

## Native regression follow-up (5 December 2026)

The SHA-256-pinned community research 2.0.0.7 runtime independently reproduced
4 logical tools (exit 0), 5 and 8 tools (SIGSEGV, exit -11), including 5/8
with the prime tower disabled. Five tools also segfaulted when the native
filament-map vector was expanded, Z-hop was disabled, or purge was moved
into the prime tower. This rules out those isolated workaround hypotheses,
not the vendor's exact internal fault. The last debug phase was auto-lift
overhang detection; no native source-level stack trace was available.
The worker now classifies a native segmentation fault distinctly and
retains the two-to-four-tool production limit.

The support adapter independently accepted each actual native leg (first
only, second only, both), with 480 base and 157 painted wall moves per
model. The per-job audit requires support in the selected underside
columns and rejects tagged support deposition in the unmarked model.

Manual directional matrix A/B: 80 and 260 mm³ appear in the G-code settings
footer but both emit 6,251.8 mm tower XY path length and 860.8 mm stationary
positive-E extrusion, with identical 237.541 mm of positive-E filament
movement inside the tower footprint. Fully embedding native settings and omitting CLI
profile overrides yielded identical paths and a default 280 mm³ matrix.
Changing the matrix vector, native calculation flag, and machine
multiplier did not alter the measured deposition. With the research-only
`purge_in_prime_tower=1` machine setting, 40/60/80/100/120 mm³ requests
emitted 6,455.31/4,599.45/3,098.35/3,197.67/3,125.51 mm of tower path
respectively; measured tower positive-E filament lengths were
245.263/174.537/117.897/121.578/118.800 mm. 160/200/260 exited 155. Stationary positive E remained
860.8 mm in each successful leg. These path lengths are not a proof of
volumetric purge or directional fidelity. Do not promote this alternate
machine option or rewrite the vendor filament-switch macro. Manual flush
controls stay blocked; the diagnostic now requires increasing total
positive-E filament movement (diagnostic only) rather than treating any change as a successful A/B.

These are local offline research measurements, not an official DEB
acceptance receipt or physical print result.

## Current merge-readiness snapshot (4 December 2026)

**Status: draft; not production-ready.** Consult native CLI logs for feature evidence, not overall green workflow status alone.

Latest reviewed diagnostic (4 December, [run 47436463720](https://github.com/gavrd7/MakerVault/actions/runs/47436463720)):
- Two independently painted models deposited all four virtual tools into their respective source footprints. Different 0.10/0.30 and 0.30/0.10 mm layer schedules sliced with the shared prime tower disabled.
- The backend now independently validates that the final ephemeral native process still has `enable_prime_tower=0` for differing two-model schedules. It refuses a contradictory explicit tower request rather than silently changing user settings. Identical schedules retain their existing native process unchanged.
- Manual 80/260 directional purge requests, both in process settings and project metadata, had identical 6,251.8 mm measured tower extrusion and 860.8 mm stationary positive-E extrusion. The 0.5/2.0 multiplier A/B was also unchanged; user editing remains blocked.
- Five- and eight-virtual-tool native CLI probes both exited unsuccessfully. The tested 2.0.0.7 offline route therefore remains limited to four logical tools, regardless of the Kobra X's documented physical feeder capacity. No physical ACE mapping or printer submission is approved.
- All workflows passed on commit `17fdbeb` before the subsequent independent-layer contract commits. The later commits need their own latest-head CI verdict; green research diagnostics are not production binary approval.


The reviewed research executable also deposited all four requested virtual
materials across **two separately painted models**, preserving model-local
seam/fuzzy annotations and matching 0.10/0.30 mm layer bands. The verified
software combination is now wired through backend admission and the editor.
A distinct two-model layer schedule fails native print validation 205 with
the tower enabled, but the otherwise identical plate **successfully sliced
with the tower disabled**. Its native output deposited the reversed 0.30/0.10 mm
bands on the second model and the original 0.10/0.30 mm bands on the first,
while all four logical tools extruded in their respective model footprints.
The 2.0.0.7 backend and workbench now admit this exact two-model painted
combination only when the user explicitly selects
`enable_prime_tower=0` in the native process overrides. It does not
automatically disable the tower or generalize to future binaries.

### Future-version partial feature approval and independent runtime gates

A reviewed official release no longer needs to pass the upstream's broken
painted-negative cutout merely to admit **basic two-to-four-tool native 3MF**.
Its minimal exact active executable receipt must show both
`single_material_gcode` and `multi_material_gcode` passed. This does
**not** permit arbitrary features: the isolated worker inspects the
already validated **source-generated** 3MF for paint attributes, native
variable-layer metadata and positive/negative parts, and independently
requires each corresponding verified feature. Two or more advanced
controls require a separate `combined_features=passed` receipt as well.
This is source-derived qualification, not a browser-provided flag, and
cannot authorize external project uploads or physical ACE routing.

The Django backend uses the same minimal native-3MF baseline for future
versions, and now derives requested painting, layer and region effects
from the owned plate configuration **before submitting a job**. Regional
volume submission separately requires a reviewed `positive_modifiers`
or `negative_volumes` feature, as appropriate, and composite
multi-model modifier admission remains restricted by its own tested
native-version list. The worker does not trust this preflight: it
independently derives its required features from the validated 3MF
triangle attributes, layer XML and nonprinting part manifest. Actual runtime hash, installer status and
worker validator checks still independently fail closed. Existing pinned
2.0.0.7 behaviour is retained, including blocked combinations.

This removes an artificial **version-update dependency**, not an
unverified capability restriction: official version 2.0.0.8 could
legitimately slice a validated plain multi-material plate after its
own approved evidence, without the UI or worker claiming that a
negative cutter or 16-tool physical ACE mapping functions.

### Native tool-count ceiling: distinguish fixture bug from upstream crash

The previous research executable slice of Kobra X with five or eight
independent tools exited with **139**, and the existing worker recorded
`engine-exited`; this is consistent with a native process crash rather
than an intentional `unsupported feature` response. The fixture
reused the same vendor filament profile names/colours as it expanded
to additional tools. The upstream `src/OrcaSlicer.cpp` CLI specifically
accumulates selected filament names into `load_filaments_set` and
uses its cardinality to decide whether to remap all filaments to one;
these duplicate identities made the earlier test ambiguous.

The revised 5/8 native experiment now uses eight distinct **fixture-only**
filament colours and names while preserving each original material's
actual profile parameters. The native package still must deposit every
logical tool inside its assigned mesh footprint, not just on the wipe
tower. A green layout/metadata fixture cannot qualify five-plus tools:
the real native executable must stop crashing and pass the G-code audit.
The selected Kobra X profile's physical ACE addressing remains separately
tracked in issue #37. Anycubic's Kobra X product information advertises
four native colours and expansion to more, but advertised feeder capacity
does not prove this CLI build handles each extra virtual tool.

### Painted negative cutter: root-cause isolation (5 December 2026)

Upstream Anycubic still recognises the Orca-family
`negative_part` volume subtype (`src/libslic3r/Model.cpp`).
The earlier **painted** negative cutout probe was being rejected by
MakerVault's own strict `validate_modifier_fixture_3mf` guard *before the
slicer started*. This was not evidence that Anycubic's slicer fails
native negative cutting. In contrast, an unpainted negative with seam
painting already passed software-only cutout G-code testing.

The diagnostic now has a distinct `painted_negative_probe` flag and
`anycubic-painted-negative-probe.marker` requiring the fixed bytes
`probe-v1`, in addition to the original research-only two-colour
modifier marker. This cannot be selected by normal worker requests.
It authorises exactly one painted printable + one unconfigured native
`negative_part` in the **research fixture only**. The converter
retains the original painted facets and the nonprinting negative
component. The native CLI must still deposit two colours on the
source model *and* deposit no material inside the target cutout.
The source diagnostic uses a **contained** negative cutter, Z=2..18 mm,
so the corrected positive-extrusion audit samples the interior cutter
Z interval only. It explicitly does **not** count legitimate solid
top/bottom caps as a failed hole. A synthetic G-code regression proves
a clean enclosed void passes while extrusion inside the actual cutout
fails. A passing cutout diagnostic is therefore meaningful G-code
evidence rather than validation of an XML subtype alone.

The 2.0.0.7 research CLI subsequently passed the contained painted
negative A/B: both T0 and T1 deposited on the model and **0.0 mm**
deposited inside the cutout (the legitimate top/bottom caps are
excluded). It also passed 25% versus 50% painted positive infill
differentials. A bounded **one painted model, exactly two verified
logical material presets, one world-space region** execution path is
now wired through MakerVault's original 3MF exporter and a separate
worker payload. The worker still independently validates the source,
requires both materials to deposit on the printable model, and uses
the real triangulated negative geometry for the zero-extrusion test.
Other feature mixes and unreviewed native versions stay fail-closed.

This is **software-only** qualification from a repackaged research
runtime, not acceptance of the unchanged official published ELF or
physical Kobra X ACE mappings. The exact vendor DEB and G-code
behaviour remain a separate version-specific release requirement.
If the official executable fails the per-job audit, MakerVault rejects
its G-code rather than silently treating a successful CLI exit as
approval.

### Native per-feature evidence cannot be inferred from a green 3MF CLI exit

The official Anycubic Kobra X diagnostic now emits a separate, bounded
`anycubic-native-feature-results.json` alongside the native directional
flush/prime-tower effect report. These report **actual boolean observations**
for multi-material source-local deposition, colour facets, seam placement,
support masks, fuzzy placement, variable layer heights, positive region
modifiers, painted negative cutouts and combined spatial effects. The exact
application version must match the verified official ELF.

Previously a single broad `anycubic-kobra-x-3mf` result assigned all nine
feature categories to `passed`, despite the controlled coloured negative
cutout having failed. That blanket mapping has been removed: the broad CLI
result covers **only multi-material G-code**. Each other qualification
category requires its own native effect result. Reports reject missing
fields, string booleans, unknown categories, version mismatches and
contradictory claims (especially a combined success when its negative
cutout or another constituent has failed).

This matters for future updates: an official binary can show functioning
colour painting and positive modifiers while reporting
`negative_volumes=failed` and `combined_features=failed`. It cannot
unlock full native 3MF parity merely by starting, slicing or producing a
green but incomplete test suite. The independently verified active
executable, native worker, printer submission and physical ACE gates
remain in place. For a *full* official acceptance verdict, every
required spatial suite must pass; failing individual experiments are
retained as explicit diagnostics for continued upstream work.

### Painted modifier per-job G-code spatial verification

The isolated research worker now executes three independent post-slice
checks before returning a result: the existing native modifier
`audit_modifier_positive_e` requires actual deposited paths inside the
nonprinting modifier's geometric region; the common
`verify_multi_material_output` requires positive-E extrusion for each
selected logical tool; and the dedicated
`audit_anycubic_painted_modifier_model` requires **both T0 and T1** to
deposit at least ten positive-E XY paths inside the original printable
mesh's source-space bounding region. A painted tool appearing only on
a wipe/prime tower does not qualify. Any unexpected third tool depositing
inside the model is rejected. Source XML, G-code, coordinate and line
budgets are bounded. Dedicated regressions cover source-local T0/T1
deposition, purge-only T1, unexpected T2, non-extruding paths and invalid
G-code/project inputs.

The new G-code audit proves model-local material deposition **only**;
it cannot prove the precise colour boundary or that a requested arbitrary
regional infill percentage changed the native toolpaths. The separate
native 25%-vs-50% research A/B showed an effect for its controlled fixture,
but a full official executable A/B suite and per-job regional differential
qualification remain necessary to expose this feature in ordinary
MakerVault slicing. The negative cutout, flush matrix, 5+ tools and physical
ACE submission restrictions remain unchanged.

### Isolated painted-positive modifier native research transport

The backend worker client and isolated slicing service now share an explicit
`anycubic_painted_modifier_research` protocol flag. It is **never selected
by the ordinary MakerVault slice admission path**. To reach the isolated
native-runner research marker, the authenticated request must use the
reviewed 2.0.0.7 schema, a bounded source-generated 3MF, an explicit native
modifier project, exactly two ordered filament profiles, and no seam-region
or cross-engine extension. The worker independently validates the original
positive sparse-infill region and painted printable triangles, then writes
the private marker that the already existing Anycubic CLI adapter requires.
Any mismatch fails before the native CLI starts.

Dedicated backend-client and worker-contract regressions cover the positive
case and invalid palette lengths, conflicting flags, cross-engine replay,
an unqualified future version, negative cutters and wall-only modifiers.
A native-command regression checks two-filament project conversion,
the single-plate CLI flags, and the preserved base/region component graph.
This is a substantial integration prerequisite but **does not** certify
an arbitrary user model's regional infill percentage, enable normal
colour+modifier slicing, validate physical ACE mapping, or approve a
publisher-authenticated release. Those separate qualification steps remain
mandatory before removing the production restriction.

### Official Ubuntu DEB runtime without an additional Docker service

MakerVault already runs a single combined `makervault-slicer` service.
Its reviewed generic worker image has Ubuntu APT dependencies required
for Anycubic's native Ubuntu 24.04 DEB: WebKitGTK 4.1,
JavaScriptCoreGTK 4.1, libtiff6, OpenGL/GLU and Xvfb. Alpine is based
on musl and APK; installing Ubuntu's glibc-linked DEB there would
introduce an unnecessary runtime compatibility problem and still would
**not** fix Anycubic's HTTP 403 CDN distribution issue. Keep the
existing Ubuntu-derived worker image, original vendor binary and
per-version `/opt/engine-store` runtime staging instead.

For an **already discovered exact official APT release** when the
publisher's DEB URL is temporarily inaccessible, the installer now
attempts an operator-seeded, SHA-matched original DEB in the **existing
engine-store volume** at:

`/opt/engine-store/official-anycubic-cache/<official-package-sha256>.deb`

The name's checksum is from MakerVault's verified official release
catalogue, **not** a value supplied by the browser or from a third-party
AppImage. Populate this directory only with the unmodified publisher
package acquired over an independently trusted official connection.
When Anycubic's publisher APT **index** is online, the installer now
stores its exact vendor-discovered version, URL, byte count and SHA-256
identities in a bounded, installer-owned snapshot inside the same
engine-store volume:

`/opt/engine-store/official-anycubic-releases.json`

If a subsequent refresh receives a network/HTTP error, that snapshot
can supply the last trusted official release selection for **up to
seven days**. It is written atomically, cannot be a symlink or a
group/world-writable file, must be owned by the active installer UID,
and is **HMAC-SHA256 authenticated using the installer token from the
deployment environment** (never saved in the engine volume). It is
revalidated against the fixed official domain, package filename,
version and SHA-256 shape before use. Replacing the file or altering a
digest, even to a syntactically valid one, cannot forge a publisher
identity without the installer token; rotating that token invalidates
prior snapshots and requires a fresh publisher-index fetch. It is never a source of approved
features. If neither the current official index nor a valid recent
snapshot exists, the installer still refuses to invent a release.

The install first attempts the normal official HTTPS download; only
when that fails with a network/HTTP error does it check this local file.
The cache may be absent; that simply leaves the original error.
A present package must be a non-symlink regular file, match the exact
official indexed byte count and SHA-256, have the same version in the
official package URL, and then pass existing `dpkg-deb` control,
resource-layout, native ELF and runtime CLI checks. It never runs DEB
maintainer scripts, trusts a community repackaging or adds a new
container. The cache is not writable by the slicing worker.

The same provenance-preserving fallback is available to the **official
native acceptance probe** (not the community research fixture). When
the official APT index or package CDN is blocked, an operator can run
`scripts/probe_anycubic_official_linux.py` against a previously
authenticated snapshot and its SHA-named original vendor package by
setting `ANYCUBIC_OFFICIAL_INDEX_SNAPSHOT`,
`ANYCUBIC_OFFICIAL_DEB_CACHE`, `SLICER_INSTALLER_TOKEN`, and, where
multiple official versions exist, `ANYCUBIC_OFFICIAL_PACKAGE_SHA256`.
The probe always prefers live HTTPS and refuses missing, expired or
unauthenticated identities. It runs the unchanged staged ELF through
MakerVault's existing virtual-display/native worker and writes the
official G-code/effect acceptance artifact. On local/offline use,
`GITHUB_WORKSPACE` and `GITHUB_STEP_SUMMARY` are optional; the
source checkout and a private text summary are used instead.
Neither a cached package nor the probe itself grants an installation
qualification receipt or physical ACE authorization.

**Limit:** These workarounds recover from publisher outages **only
after MakerVault has successfully discovered the official release at
least once**. A first-time APT index outage with no recent installer
snapshot still cannot be bypassed safely. A matching original vendor
DEB also has to be available by HTTPS or in the existing checksum-named
cache. Official executable and per-feature native qualification are
still independently required.
The separate full-feature native approval and hardware gates remain
unchanged.

### Shared palette, verified transport, and painted-region qualification status

MakerVault's shared `prepare_multimaterial_plate` now selects the existing
`export_modifier_3mf_fixture` for Anycubic plates containing nonprinting
volumes, just as it already does for Snapmaker. The common native palette
retains the source owner's base T0, separately assigned painted T1, and the
child `modifier_part` setting. A backend regression constructs a real
V2 painted source with a valid mesh fingerprint and a 25% contained infill
modifier, then checks the resulting native 3MF role graph, face state and
regional setting. This remains an **offline preparation capability**, not
a feature-admission bypass.

The authenticated backend-to-worker client now uses
`anycubic_native_3mf_qualified(version)` instead of an obsolete
`version == "2.0.0.7"` transport restriction. A newly installed version
still needs the exact active binary's installer receipt, and the worker
independently checks the installed hash; installation/CLI startup alone
cannot authorize 3MF execution. Regression tests verify an unqualified
version is rejected before network dispatch.

The isolated two-colour modifier research validator is intentionally
narrower than the generic modifier validator: it now admits exactly
one painted printable part, one **positive sparse-infill modifier** and
only base `extruder=1` owner metadata. It rejects negative parts,
multi-region assemblies, wall-only modifications, painted nonprinting
meshes and alternative extruder IDs. This prevents an already failed
native painted-negative cutout or an untested mixed setting from
appearing qualified. The native research probe and software conversion
are not substitutes for full production G-code spatial audits and
publisher-authenticated executable acceptance.

### Shared editor-to-worker painted positive modifier contract

The first two-material contained positive modifier candidate now has a
cross-layer structural regression. MakerVault's existing
`export_modifier_3mf_fixture` receives a source-verified V2 colour-painted
model, a T0 base assignment and a T1 painted facet, plus a genuine
non-printing positive infill region. The test checks the native component
roles and painted source facets, then passes those exact 3MF bytes to
Anycubic's isolated native conversion adapter.

This exposed a concrete incompatibility: the common palette exporter writes
the base model's `extruder=1` metadata, which the previous research
modifier validator rejected. The converter now admits **only that exact
base extrusion assignment** in explicitly requested two-colour modifier
research, while continuing to reject remapped tools, unknown metadata,
painted modifier geometry and ordinary modifier requests. The dedicated
worker contract workflow runs this regression independently of full
backend tests.

The unchanged 2.0.0.7 community research executable previously produced
source-local T0/T1 positive deposition and a 25% to 50% interior infill
change for this class of fixture. This is not equivalent to official binary
approval or a production G-code audit of an arbitrary user's modifier
footprint. It deliberately does not lift combined colour+modifier
submission admission. The painted **negative** fixture still deposited
875.286 mm of interior extrusion and remains explicitly unqualified.

### New-release modifier and negative-volume qualification

The common modifier validator no longer permanently restricts Anycubic
single-model positive modifiers and negative volumes to the diagnostic
2.0.0.7 schema. An exact new official engine release is eligible only
after the active, SHA-matched installed binary has a *passed native 3MF
feature receipt* (including positive and negative volume coverage) under
the existing installer/backend/worker qualification contract. A missing,
unreviewed, failed or mismatched receipt refuses execution. The original
2.0.0.7 offline qualification remains in place; it does not certify
publisher authenticity.

This change does **not** qualify or unlock multi-model composite volumes,
multi-tool modifier plus painting combinations, nonstandard geometry
combinations, ACE physical tool routing, or printer submission. Those still
need independently demonstrated native regional effects before the relevant
admission and worker gates can be lifted.

### Two-model independent layer G-code approval

The 2.0.0.7 offline diagnostic has genuine model-local T0–T3
deposition with differing schedules, but the initial queued-job check
only audited the first nonempty `variable_layer_profile` against
aggregate positive-extrusion Z heights. That could incorrectly approve
an output where the second model silently kept its default layers.

The execution path now reuses MakerVault's established per-object
positive-E XY-footprint layer auditor for **two-model Anycubic jobs**.
It validates requested heights on *both* owned model regions, including
the unchanged baseline process layer height for an unedited neighbour,
before any G-code is stored. Distinct XY regions and sufficient actual
deposited Z steps are required; failure rejects the slice. Single-model
Anycubic and other engines retain their existing audit routes. Backend
regressions cover valid independent layers, an ignored request on
either model, default-height preservation, and non-extruding output.
This increases the integrity of an existing offline feature; it does
not qualify a new binary, feeder, custom flush matrix or physical print.

### Reviewed future-version two-model parity

The two-painted-model seam/fuzzy/layer route now accepts **either** the
specifically researched 2.0.0.7 schema **or** a newly installed official
version with an active, exact-binary, passed native 3MF feature receipt.
Previously, a hard-coded 2.0.0.7 comparison prevented a future qualified
version from reaching the shared editor and semantic-process mapper. Backend
plate admission, frontend readiness and native process mapping now use the
same qualification contract. A binary merely being downloadable, installed
or able to launch does not pass the gate; an unreviewed update remains
restricted. The narrow 2.0.0.7 per-object infill test does not automatically
transfer to a new release, and the physical feeder/transport gate is unchanged.

### MakerVault editor parity and two-model Z validation

The shared Prepare workspace and desktop/mobile submission path now use the
same semantic layer-band comparison as the backend's validated native adapter.
Reordering valid bands or representing the same three-decimal Z values with
equivalent numeric strings does not create a different layer schedule. Two
independently painted models with genuinely different schedules still require
the user to select `Enable prime tower = Off` in Process settings; the editor
explains this requirement rather than silently rewriting the user's saved
process. The isolated job preparation independently checks the effective
native process and rejects contradictory tower positioning requests.

This is an editor/contract consistency change, **not** a new slicer feature
qualification. Native 2.0.0.7 five/eight-tool probes and manual directional
flush A/B remain negative; physically verified ACE bay mapping and official
publisher-binary installation remain outstanding.

The research track now uses separate effect tests for support blockers
(with a manual positive control and clipped support geometry), regional
seam enforcer/blocker starts, and a two-colour contained positive modifier
that measures both tool deposition and 25%/50% regional infill. These are
not yet promoted as working user-facing features. In particular, the zero
automatic-support baseline does not prove a support blocker works.


- The checksum-pinned **community-repackaged** 2.0.0.7 executable sliced four independently mapped materials, multi-channel painting, and correct 0.10/0.30 mm deposited layer-height bands, including combined paint + layers. None establishes official package provenance or hardware compatibility.
- Negative volumes and seam-painted negative volumes produced zero extrusion inside the cutout fixture.
- Native positive modifiers are now **effect-verified** using the unchanged community-packaged CLI: identical contained region with 25% native infill produced 2,175.626 mm of source-local regional extrusion versus 3,849.15 mm at 50%. Wall-loop modifiers also sliced; native seam + contained modifier sliced. Previous native exit 156 was a below-bed modifier geometry issue, now detected before CLI execution with an actionable rejection.
- Native manual support-paint enforcers now have **actual geometry evidence**: the same watertight overhang fixture produced 0 mm of below-cap support-region extrusion without the enforcer and 2,266.94 mm with painted underside enforcers. Both used the same native preset and manual-support settings.
- The authenticated backend/client/isolated-worker native 3MF admission path is now wired for source-verified MakerVault projects under the **software-qualified 2.0.0.7 schema**. It accepts bounded common 3MF, native palette and single-material modifier projects, with a separate original-seam + region flag; arbitrary vendor project uploads and contradictory flags remain rejected. Other engine versions remain installable but must qualify their advanced project format independently. The production runtime must still pass a separate official publisher provenance/approval gate before any of these paths can execute.
- The dedicated Anycubic contract workflow now includes native converter regressions. The core real-binary job requires confirmed project/material/layer/cutter/contained modifier evidence, regional infill-density *effect*, seam + region acceptance and actual support enforcer extrusion changes (the exact verified fixtures).
- **Native prime tower position is effect-verified** with the unchanged 2.0.0.7 executable: requesting (30,30) or (220,205) moved all 17,200 measured deposited tower strokes (6,251.8 mm) to the requested region, with no extrusion at the other target. The existing MakerVault Orca-family position adapter already supplies these settings. This does not prove the physical purge mechanism.
- **Flush volumes remain unqualified:** the 80-versus-260 user-requested matrix changed G-code size but **did not change prime-tower XY extrusion** (6,251.8 mm both runs). A follow-up A/B now measures stationary positive-E purge commands independently; do not silently claim directional flush control works.
- **Five/eight virtual tool research**: eight-model slicing was rejected by the unchanged native CLI. The diagnostic now separately tests five versus eight to distinguish a four-tool limit from a malformed expanded fixture. The exact Kobra X 2.0.0.7 user-facing *offline* planner is newly connected to the existing common native palette route, bounded to two–four virtual tools, without inferring ACE feeder bays or permitting printer submission.
- **Outstanding merge gates:** publisher-authenticated Linux binary discovery, install/update/rollback lifecycle and actual production executable acceptance; latest-head end-to-end CI for the Kobra X logical palette; detailed fuzzy/seam placement checks; positive modifier combinations with colour and multi-model; directional flush behaviour; five/eight-tool native limit classification; physical ACE slot mapping and printer submission. Hardware validation remains separate.

Verified native prime tower and semantic effects: https://github.com/gavrd7/MakerVault/actions/runs/47035419235

Verified feature-specific support and modifier evidence: https://github.com/gavrd7/MakerVault/actions/runs/47028374017

Earlier verified advanced-feature reference: https://github.com/gavrd7/MakerVault/actions/runs/47006068859

**Merge criteria:** passing native tests and ordinary CI; safe version-scoped production admission with bounded inputs; genuine parity or precisely justified feature gates; publisher provenance; no unverified physical compatibility claims.

---

Status: **development only**. This is not an approved slicer runtime or a statement of hardware compatibility.

## Alternate flush matrix placement experiment

The reviewed upstream Anycubic CLI source recalculates
`flush_volumes_matrix` when selected filament-colour overrides are present
or when no matrix is loaded from the 3MF project. The official native test
now compares the existing process-setting A/B of 80 versus 260 mm³ with
a second **isolated research-only** A/B that embeds the exact, bounded
directional matrix inside `Metadata/project_settings.config` before
calling the unmodified vendor executable.

The alternate variant requires an internal `v1` marker, a 2–4-material
palette, finite 0–800 mm³ values and zero self-flush entries. No production
request, browser control or printed job can enable the experiment. Its
results are logged independently: only an effective *production-equivalent
process* test counts toward the current `flush_volume_effect` promotion
gate. If the embedded project matrix has a measurable effect where the
process override does not, MakerVault can subsequently implement a
safe per-job adapter and directional extrusion audit before exposing manual
flush controls. These native tests are pending accessible original DEBs.

## Directional flush-volume native source investigation

The published Anycubic `src/OrcaSlicer.cpp` CLI code contains a
colour-driven `flush_volumes_matrix` recomputation path when the CLI
provides selected `filament_colour` values. Under that condition it
resizes and replaces the per-direction matrix with values calculated
from material colours, after reading preset/project settings. This gives
a plausible source-level explanation for our earlier **80 vs 260**
requested-matrix A/B producing the same deposited prime-tower volume,
despite different input settings. The public source tree predates the
verified 2.0.0.7 distribution, so the binary's exact implementation
remains an independent qualification question.

Do **not** rewrite G-code or silently pretend a user-entered purge matrix
was honoured. The new official native test records whether directional
flush control has a separately measured effect, independently of
prime-tower position. Until it passes for the selected official runtime,
treat manual directional flush-volume control as unqualified. Colour-driven
automatic purge, if generated by the native slicer, is a separate native
behaviour and does not prove manual volume control.

## Native Linux display parity

The official Anycubic Linux binary is a GUI-linked GTK/WebKit executable
even when used for headless slicing. The production generic slicer image
now supplies `xvfb` and `xauth` in addition to the vendor's `libtiff6`
dependency. Both the installer `--help` admission test and the isolated
worker's actual STL/3MF slicing execute Anycubic under the same
fixed-size private virtual X display used in the official diagnostic.
OrcaSlicer and the other engines keep their existing offscreen paths.
Host `DISPLAY` and `XAUTHORITY` are not inherited.

This removes an avoidable environment discrepancy between the
publisher-binary acceptance workflow and production installation,
but it **does not** replace an actual runtime acceptance run.
The publisher's Linux DEB remains the only approved source.

## Real native four-colour painting admission

The official Anycubic CLI acceptance now constructs a *single source cube*
with native colour facet states for T0, T1, T2 and T3. The existing native
runner must generate G-code where **all four tools deposit moving positive-E
segments inside the original model footprint**. Prime-tower extrusion and
tool-change commands alone cannot count. A second run exercises the same
four-colour source with seam, support and fuzzy masks plus variable layer
heights; its output must also pass the deposited-layer-height audit.

This is a stronger distinction between a valid 3MF archive and native
feature *effects*. Until the original publisher executable is accessible
and passes both fixtures, four-colour combined painting remains
**unqualified on any new version**, and the hardware ACE feeder map
remains unverified. The added local audit checks logical tool and model
footprint, not visual fidelity of colour boundaries or print quality.

## Offline three-/four-tool and combined-feature regression coverage

The Anycubic project adapter now has additional structural tests for three
and four independently assigned logical tools, including exact native
filament-colour vectors, per-object extruder metadata and component
membership. The official native acceptance suite has a **separate
three-tool Kobra X plate** which must deposit T0, T1 and T2 inside their
respective model footprints; a passing four-tool plate cannot substitute
for this test. Five/eight-tool research remains diagnostic only and does
not lift the current qualified four-tool ceiling or claim ACE feeder parity.

Additional project round-trip tests check that four-colour facet painting,
seam, support, fuzzy skin and variable layer ranges can coexist in a
source-validated 3MF without dropping annotations. A separate two-model,
three-tool test checks per-model paint metadata and layer ranges are not
misapplied to a second model. These tests **prove the MakerVault adapter
preserves structural intent**, not that the official Anycubic binary
honours every combination. The official real-CLI fixture must still
succeed and verify resulting G-code effects before a feature or
combination can be described as end-to-end qualified.

Source-local G-code audits for three/four logical materials also reject
deposition from the wrong tool, even if the G-code contains positive E
elsewhere or a purge tower exists. Physical ACE address mapping and
printer submission remain separate hardware tests.

## Production native acceptance hardening (3 December 2026)

The production generic slicing-worker image now installs `libtiff6`,
which is required by the vendor's Ubuntu 24.04 Anycubic Slicer Next
2.0.0.5+ ELF. The disposable official probe already installs that library;
omitting it from the production image could produce a false green CI probe
and an unusable installed runtime.

The real official native single-material worker fixture now checks a
bounded sequence of **positive-E moving XY G-code** instead of trusting
`G1` appearing in a nonempty file. Comments, non-extruding travel moves,
stationary purges, retractions and invalid UTF-8 cannot pass. This is a
real STL-to-toolpath check, not physical printer validation.

Both original publisher ELF and the generated immutable `AppRun` launcher
are independently checked before the worker admits the engine.
The engine-store origin receipt binds the actual ELF SHA-256 and indexed
vendor package SHA-256 to its exact version. Changing only the native
executable while leaving the wrapper untouched now fails registry
verification. Reviewed feature-evidence promotion also re-hashes the
underlying publisher ELF; older review evidence cannot bless a replacement.
The separate worker validation remains required even after a successful
installation or a reviewed feature-suite artifact.

An upstream Anycubic Linux APT bug reported on 1 December 2026 documents
HTTP 403 responses for both the official package index **and** the DEB,
independent of GitHub-hosted CI. Upstream issue:
https://github.com/ANYCUBIC-3D/AnycubicSlicerNext/issues/21
The approved publisher origin stays unchanged; no community-repackaged
binary or unverified mirror is used as an installation fallback.
Only the native official-binary job can establish end-to-end parity once
publisher distribution becomes accessible.

## Official-source-only release gates

The **community-feature-diagnostic** CI job executes a SHA-256-pinned
third-party repackage for isolated development experiments only. Its
source-local material, support, seam, modifier and layer results can guide
feature development, but do not satisfy the official-binary promotion gate.
No community executable is offered for install, passed to the production
runtime or treated as a publisher-authenticated build. The separate
manual official-DEB workflow remains the sole publisher provenance and
native executable qualification route. Its CDN access issue remains
unresolved.

The installer additionally verifies both the APT-listed package SHA-256 and
Debian control `Version` against the package actually staged before it can
publish an engine version. The embedded application build version is checked
separately because it can differ from the Debian control version.

Native Kobra X prime-tower placement and directional flush-volume effects
have separate A/B G-code diagnostics. A successful broad native 3MF fixture
does not imply either effect works. The official diagnostic writes each
effect's true/false result in a bounded, exact-version report and maps those
results into the common compatibility schema. This keeps the proven
prime-tower movement separate from the outstanding flush-volume effect
investigation. Neither establishes ACE physical feed routing.

## Reviewed exact-version native 3MF promotion

The official Anycubic probe emits a version- and launcher-SHA-bound CI
evidence artifact after executing the real publisher ELF through MakerVault's
native STL and 3MF fixture suites. Fixture exit codes, names, original ELF
SHA-256 and official package digest are retained. Its results do **not**
automatically change runtime permission.

The installer-UID-only `slicer_worker.native_suite_promotion` command
requires an explicit reviewed artifact and checks its named suites,
original official DEB provenance, unchanged installed launcher identity
and existing qualification receipt before atomically recording the
confirmed feature outcomes. It is not exposed through the web API.

The backend and isolated worker each gate newer Anycubic native 3MF projects
against the **exact active executable SHA-256 and promoted full native
fixture feature evidence**. The Kobra X offline planner, worker 3MF
envelope, shared source-local spatial G-code auditor and editor capability
advertisement now respect this version-scoped qualification. The existing
2.0.0.7 offline schema remains available. Neither path permits more than
four Kobra X virtual tools, automatic ACE physical addressing or printer
submission.

The same versioned evidence schema exists for all seven engines; the
Prusa installer already records real single-material extrusion. Native
fixture adapters for the other engines are represented in the shared suite
catalogue, but must still emit individually tested, version- and
binary-bound CI artifacts before advanced capabilities can be promoted.
This remains a real integration gap, not evidence that every future
upstream version is automatically compatible. Details:
`docs/development/slicer-version-compatibility.md`.

## Shared seven-engine feature-evidence contract (3 December 2026)

The installer now writes `native-compatibility.json` inside each installed
engine/version folder, for **all seven engines**, in addition to the existing
immutable installed executable identity. The receipt binds the exact
`engine`, `version`, and installed `binary_sha256`, and tracks the same
feature categories: real single/multi-material G-code, colour/seam/support/
fuzzy painting, variable layers, positive/negative modifiers, prime-tower
placement, flush-volume *effect*, combinations and physical submission.

Every feature has the same `passed`, `failed`, `not_tested`, or
`not_applicable` vocabulary. **No unknown test is silently passed.**
AppImage and Anycubic installers currently record successful CLI startup,
not real G-code acceptance; the existing Prusa native install fixture can
also record demonstrated single-material extrusion. Extra categories remain
`not_tested` until a concrete engine/version real-output fixture supplies
verified evidence. The authenticated installer status returns read-only
compatibility receipts for the exact installed binaries; absent or tampered
receipts are reported as unknown (legacy installations do not lose their
existing manually qualified features). Reporting receipts do not override
backend/worker native-project admission and do not authorize printer I/O.

The dedicated shared compatibility contract workflow checks all seven engine
keys, identical feature names, default fail-closed results, Prusa's separate
extrusion evidence, exact hash/version invalidation and path tampering. The
existing engine-specific native workflows remain the source of substantive
feature-effect proof; they still need wiring into a reviewed, per-version
promotion workflow before future releases automatically acquire feature
capability entries. No deployment should treat an installation receipt as a
full-parity certificate.

## Cross-engine update lifecycle audit (3 December 2026)

The engine store, version identities, installed-version activation, rollback,
uninstall and printer-independent worker authorization are shared across
OrcaSlicer, Creality Print, Bambu Studio, PrusaSlicer, Snapmaker Orca,
Elegoo Slicer and Anycubic Slicer Next. Their official *distribution*
mechanisms necessarily differ (GitHub AppImage, reviewed Orca binaries,
official signed Prusa Flatpak, and Anycubic APT DEB). Version-specific
native acceptance also differs: installed binary identity or `--help`
is **not** comprehensive feature-parity qualification. Some engines have
more extensive real-output acceptance fixtures; the explicit native project
gates in the backend and worker remain engine/version scoped.

The installer now shares the same update-activation rule for all seven:
**first installation of a new engine activates it; installing a different
version of an already active engine leaves the working version active.**
The newly staged version remains available through the common installed
version selector for an explicit switch and rollback. This avoids a newer
unqualified slicer silently replacing a known working engine, regardless
of its upstream distribution format. Only an independently tested
version-specific feature contract may enable native painting, modifiers,
multi-material and other advanced combinations. This rule does not
automatically guarantee all features on future publisher versions.

Outstanding parity work for all engines: consolidate capability evidence
and version-qualified native feature tests into a common source of truth,
then execute the real-output fixture suite against *each newly published*
official engine version before promoting its advanced feature support.
Do not infer new-version compatibility merely from an unchanged CLI,
distributor checksum, profile schema or successful installation.

## Managed official versions and future-feature qualification (3 December 2026)

The Anycubic engine manager now has an **official-only, dynamic DEB lifecycle**
wired into its existing `/catalog` and `/install` APIs. It reads Anycubic's
published Ubuntu 24.04 `Packages` index over TLS and supports multiple indexed
application versions. It takes the actual **application version from the
vendor filename**, not Debian's unrelated package `Version`; staging checks
the embedded `resources/build-version.txt` exactly before activation.
The selected indexed SHA-256, URL, byte count and version must all agree.

The isolated installer downloads only from
`cdn-universe-slicer.anycubic.com`, rejects redirect and alternative origins,
checks SHA-256 and exact size, validates DEB control metadata, extracts without
running package scripts, and retains the vendor ELF unchanged. Its native
launcher must pass a headless CLI check. The stage is then renamed into
`versions/anycubicslicernext/<app-version>/` and offered for activation through the
existing atomic store manifest. Older versions stay installed and can be
reactivated; uninstall remains the shared lifecycle. If an Anycubic release is
already active, installing a **newer unqualified schema** preserves that
known-working active version rather than automatically switching away from
working MakerVault features. A reviewed version can be activated explicitly
through installed-version management. Failed download, staging, version
mismatch or CLI checks leave the active version untouched. This is
a **new code path**, not yet verified against an accessible live vendor DEB
from the production environment. HTTP 403 may still prevent discovery.

**Feature parity is never assumed from a successful version download.** On
each future update the official native qualification workflow now exercises
the *actual vendor ELF* with (1) a real STL-to-G-code worker fixture and
(2) the rigorous Kobra X 3MF acceptance suite for four materials, painted
colour/seam/support/fuzzy, layers, modifier effects and key combinations.
The fixture must return failure if those checks regress. Version-specific
backend and worker admission remains limited to explicitly qualified native
schemas (currently 2.0.0.7); newly installed versions can execute their
basic native STL flow but do **not** automatically inherit untested 3MF or
physical ACE submission permissions. Promote a newer version's feature
capabilities only after official-binary tests pass and its specific admission
rules have been reviewed. Existing older versions provide rollback.

The official APT index metadata is bound to the vendor's HTTPS hostname and
download checksum; this does **not** constitute an independently verified
APT GPG signature. Do not describe it as publisher-signature verified.

## Distribution mirror research

The MineTech13 packaging script lists two Anycubic-branded APT origins:
`https://cdn-universe-slicer.anycubic.com/prod` and
`https://cdn-platform-slicer.anycubicloud.com/prod`. It falls back to the
second if the first is unavailable. This may explain why that project can
retrieve native DEBs when our first-origin GitHub runner receives HTTP 403.
**The second hostname has not been independently established as a
publisher-authorised source by this audit**. Accordingly MakerVault does
not add it to its approved installer origins or substitute a community
published DEB checksum for authenticated upstream metadata.

Before enabling a second official download origin, confirm its ownership
through an Anycubic-published reference or a trusted repository signature;
verify matching index and immutable DEB digests across origins where possible.
Only then qualify the actual vendor ELF through the staged launcher. The
official-origin restriction is intentional, not a reason to rely on
community-repackaged AppImages.

## Continuation: official staging and higher-index material auditing

- The isolated manual official-DEB probe now calls
  `stage_verified_official_deb` and launches the **staged candidate AppRun**,
  not merely the originally extracted `usr/bin/AnycubicSlicerNext`. This
  exercises MakerVault's resource relocation and real vendor library paths
  while still refusing automatic activation.
- Staging records **two separate hashes**: the original publisher ELF digest
  for binary provenance, and the generated worker entrypoint digest for the
  engine-store identity that would eventually be activated. These must never
  be substituted for each other.
- The common native material-palette resolver, ordered preset mapping and
  shared plate-preparation adapter now accept an explicit, internally
  qualified maximum of up to 64. The paint-slot binding adapter also uses
  the supplied limit, so tool index 18 is not incorrectly refused as a
  universal 16-colour maximum. Regression coverage independently tests
  logical T18 on a synthetic 19-preset plate and a painted material index.
- No engine's request handler currently supplies a larger limit. The
  Anycubic 2.0.0.7 app/worker still requires **at most four** material
  presets, and unqualified printers cannot submit multi-material jobs.
  Expanding the shared code is architectural preparation only.
- A prior full backend CI failure was traced to changing the established
  default validation error text from "sixteen" to "16"; that contract is
  restored, while higher explicitly qualified counts have dynamic wording.

## Latest official-source and scalable palette development

The publisher CDN remains the only approved origin for Anycubic native binaries.
The index parser now supports multiple distinct immutable DEB candidates with
an exact SHA-256 selector (`select_official_package`). The manual official
probe can use `ANYCUBIC_OFFICIAL_PACKAGE_SHA256` to target an index-listed
release instead of incorrectly assuming there will always be one. When the
index lists more than one version and the operator did not provide the digest,
it deliberately fails closed. It now fails the CI job when the original vendor
CLI cannot run, instead of merely printing the failure and returning success.
This is **diagnostic selection**, not an enabled production installer or proof
of APT repository signature verification.

The shared `derive_native_tool_order` routine supports an explicit
`maximum_materials` limit and native-preset ordering and resolution support
an explicit `maximum_tools` limit (up to 64 only when a trusted caller
supplies the qualified capacity), so a future qualified 19-tool engine can
reuse existing feeder-ID-to-virtual-T-to-preset mapping. **All current production call sites
still default to 16; the Anycubic 2.0.0.7 backend/worker still admits no more
than four.** Regression tests check default rejection of 19 and deliberate,
separate 19-slot logical planning. This does not imply native T18 acceptance
or permit printer submission.

## Community Linux packaging investigation (3 December 2026)

The independently maintained [MineTech13 Linux packaging project](https://github.com/MineTech13/anycubic-slicer-next)
does **not** compile a separate slicing engine. Its documented pipeline reads
Anycubic's official Ubuntu 24.04 APT `Packages` index, downloads the versioned
DEB with the index SHA-256, extracts the vendor binary and companion resources,
reads `resources/build-version.txt` (distinct from the DEB package version),
then repackages the files in AppImage/Flatpak runtimes. Its tests check library
resolution and GUI startup under Xvfb; **those do not establish MakerVault CLI
slicing acceptance or official distribution approval**.

The community packaging notes identify practical runtime constraints: Ubuntu
24.04-linked glibc (AppImage documentation says 2.38+), GTK, WebKit2GTK 4.1,
GStreamer, and the correct runtime resource paths. The Flatpak's bundled GNOME
runtime is not a suitable substitute for MakerVault's isolated worker engine
store. Inspect only the launcher environment and native library/resource layout,
not a community runtime as the publisher's approved download source.

The existing MakerVault official probe already targets the same APT
`.../prod/dists/noble/main/binary-amd64/Packages` endpoint, validates the
DEB SHA-256, extracts package data without executing post-install scripts and
inspects the actual build-version file. **The community workflow does not yet
explain or solve the HTTP 403 experienced by the MakerVault GitHub-hosted probe**.
Do not bypass CDN access controls, trust a community checksum as vendor signing,
or promote a community AppImage to a production release. Record a successful
official origin fetch and exact versioned CLI acceptance before enabling managed
installation.

## Cross-engine chained-feeder audit (3 December 2026)

- `PrinterFilamentSlot` identifies a bay by
  `(printer, system, unit_index, slot_index)`; equal local bay indexes on
  separate feeder units remain different database records.
- The common routing layer maps stable `slot_id` values to zero-based native
  logical tool indices; printer/feeder physical addresses never directly
  become slicing T codes.
- `derive_native_tool_order`, `MAX_NATIVE_TOOLS` and
  `ordered_material_profile_ids` currently limit general Orca-family palette
  preparation to **16** unique materials. This is a shared ceiling, not a
  printer model's guaranteed capability.
- Creality multi-STL execution currently qualifies **two** logical materials;
  other engines also have distinct profile, version, feature-combination and
  hardware gates. No generic 16-slot physical submission guarantee exists.
- The Kobra X documented 19-channel configuration must eventually use a
  separately qualified extension of shared palette limits. Its 2.0.0.7
  four-tool admission remains active after five/eight-tool diagnostic failure.
- Regression coverage now checks four simulated feeder units each with
  local slots 0–3, including reordered T0 bindings, and rejects a seventeenth
  material under the existing shared limit.

## Upstream and distribution

- Source: https://github.com/ANYCUBIC-3D/AnycubicSlicerNext (AGPL-3.0, OrcaSlicer-derived).
- Official desktop downloads: https://www.anycubic.com/slicerNextDownload. Linux is distributed via the vendor's Ubuntu 24.04 APT repository / DEB package, not as an official GitHub AppImage.
- The offline APT index parser lives in `slicer_worker/anycubic_release_index.py`; it accepts official APT relative paths, binds package filename + SHA-256, and does not approve execution. The `slicer_worker/anycubic_deb_inspection.py` preflight checks package SHA-256 and DEB control metadata **without executing package scripts**. Neither module is yet connected to the engine installer.
- A third-party AppImage is not an official Anycubic release and must not silently replace the official distribution.
- The upstream GitHub repository currently has no published GitHub Releases assets. Do **not** assume the Orca release asset naming scheme or hard-code one manufacturer's current version.
- Anycubic advertises Windows, macOS (Intel/Arm), and an Ubuntu 24.04 Linux download. A desktop download does **not** establish compatibility with MakerVault's isolated Debian runtime.
- Next step: inspect the official download manifest/API and immutable checksums; confirm Linux executable/CLI and dependencies in an isolated worker before enabling installation. Reject HTML pages, unsigned redirects, ambiguous filenames, or mutable URLs without a verified digest.

## Verified current Kobra X guidance

- Official release notes for **v1.3.9.0** explicitly announce Kobra X model support: https://wiki.anycubic.com/en/software-and-app/new-page-anycubic-slicer-beta(orca-version)/anycubic-slicer-next-(orca-version)-update-record/v1-3-9-0
- Official quick start: select **Kobra X / Anycubic PLA / 0.4mm nozzle / 0.2mm layer**: https://wiki.anycubic.com/en/software-and-app/new-page-anycubic-slicer-beta(orca-version)/anycubic-slicer-next-slicing-software-quick-start-guide
- Official Kobra X error 10116 guide requires the **Anycubic Kobra X 0.4 nozzle** native profile with complete, unmodified machine start/end G-code; do not invent or strip the G-code: https://wiki.anycubic.com/pt/error-codes/10116-code/kx
- Official **v2.0.0.7** updates Kobra X-compatible PETG High Speed, PETG Translucent and PLA Wood presets: https://wiki.anycubic.com/en/software-and-app/new-page-anycubic-slicer-beta(orca-version)/anycubic-slicer-next-(orca-version)-update-record/v2-0-0-7
- Version-matched printer presets may be installed or downloaded by the desktop application instead of being present in the older GitHub source. Capture and hash the actual official distribution resources and inheritance before enabling MakerVault imports.

## Expandable material capacity (architecture versus executable qualification)

MakerVault must not equate one feeder, one extruder, one virtual tool or one
physical filament channel. Multiple connected feeder units require a stable
`(feeder family, unit ID, slot ID)` identity, separate from the slicer's
zero-based logical T numbers. The existing common native palette currently has
a 16-tool ceiling; that is **not** sufficient for every documented machine.
Any future expansion must update shared producer, backend, worker and user
interface limits together with version-scoped native fixture coverage.

- Creality's supported CFS configurations can reach **16** material channels;
  the actual installed feeder count and printer model determine availability.
- Anycubic documents **19** Kobra X channels in the expanded configuration:
  three integrated channels plus four ACE 2 Pro units of four channels each.
  `documented_kobra_x_material_capacity` records this as manufacturer
  capacity *without approving slicing or hardware communication*.
- Anycubic 2.0.0.7 has presently passed **two–four** logical material offline
  tests only. Real five- and eight-material diagnostics rejected those jobs.
  Do not lift the per-version four-tool admission gate or conflate documented
  hardware capacity with binary support.
- Larger configurations need independent native-profile topology inspection,
  T0–Tn source-local positive-extrusion verification, distinct colour/purge
  checks and finally physical printer/feeder mapping validation.
- Other manufacturers, including AMS variants, must use their own verified
  model and feeder-family capacities rather than inheriting CFS/ACE limits.

## Native integration contract

1. Extend the existing installer/release discovery and isolated engine-store flows with a separate `anycubicslicernext` engine key. Install, update, rollback, and uninstall must remain version-driven, never pinned to a single release.
2. Keep upstream executable and original native printer/process/filament presets; map MakerVault's existing editor state into temporary Orca-family JSON/3MF representations without mutating saved presets.
3. Compare native CLI switches, preset inheritance, custom 3MF annotations, G-code metadata and printer/filament compatibility with upstream Orca, Snapmaker Orca and Elegoo before enabling jobs.
4. Qualify STL, 3MF, multi-object, native colour/seam/support/fuzzy painting, variable layers, positive/negative modifiers, prime towers, and mixed feature combinations with official native-binary A/B fixtures. No silent feature dropping.
5. Use the shared preview/thumbnail, filament-colour, bed, engine manager, and native material-routing infrastructure. Do not add another UI or build a custom slicer.
6. Preserve fail-closed worker admission and exact installed-version identity. Printer submission is a separate capability from offline G-code production.

## Kobra X, ACE and future machines

- A single-nozzle, multi-filament machine is **not** a multi-toolhead machine. Virtual slicer tools, internal extruder-settings vectors and physical ACE feeder slots have separate identities.
- Kobra X supports four colours natively; Anycubic documents expansion up to **19 colours** when using four ACE 2 Pro modules. The expanded configuration requires additional filament hubs. Never enforce a fixed four-material cap. Exact firmware slot identifiers and switching protocol still require evidence.
- The inspected upstream `6103ed8b511609658d00d0538cc7f0609cdb57da` source commit dates to **2026-02-02**, older than the vendor's later 2.0.x Linux DEB distributions. Its Anycubic vendor profile index lists Kobra 3 and Kobra S1, but no Kobra X machine preset. **This does not mean Kobra X is unsupported by current Anycubic Slicer Next**: Anycubic's official v1.3.9.0 changelog explicitly added Kobra X; its current Quick Start Guide selects Kobra X and its v2.0.0.7 notes include Kobra X filament presets. **Do not assume current binaries match this old public source tree**; establish source-to-binary correspondence and inspect the actual vendor-installed profiles before claiming Kobra X support. Vendor-installed/downloaded profiles may differ; do not invent a Kobra X profile or use Kobra 3 dimensions/commands as a substitute.
- Validate native purge/flushing, cut/retract, material transitions, prime tower, per-filament temperatures, and generated G-code against the target printer profile.
- **Kobra X is not compatible with the first-generation ACE Pro**, according to Anycubic's official FAQ. ACE Pro, ACE 2 Pro and later successors must use explicit device-family adapters; never automatically reuse a first-generation protocol. Never silently substitute one family's slot indexes for another.
- Hardware printer submission and live ACE mapping remain unverified until dedicated fixtures or hardware tests prove protocol correctness. Offline slicing can be qualified independently.

## Merge gates

- [x] Offline parse/validation foundation for checksum-addressed Anycubic APT DEB metadata (not a running installer)
- [x] Offline DEB control metadata / SHA-256 inspection (no package installation, runtime execution or approval)
- [x] Exact Kobra X machine identity / machine G-code script hash preflight (not yet routed to execution)
- [ ] Verified official cross-platform distribution and immutable digest/version discovery
- [ ] Installation/update/uninstallation through the existing engine store
- [ ] Exact Linux runtime identity and native CLI execution
- [x] Engine/version-scoped candidate JSON inheritance through existing resolver
- [ ] Official version-matched profile discovery, native preset import and runtime validation
- [ ] Feature-parity fixture coverage (including combinations) without arbitrary restrictions
- [x] Model-level Kobra X / ACE family compatibility safeguards without physical slot assumptions
- [ ] Kobra X single-nozzle multi-filament tool/feeder semantics and native G-code verification
- [ ] ACE family differences, safe physical mapping and capability reporting
- [ ] Shared UI/profile/version/thumbnail integration
- [ ] End-to-end CI and documented hardware-only validation gaps

The initial `slicer_anycubic_topology.py` module is a deliberately small safety foundation, **not** an engine activation.

## Official executable feasibility (December 2, 2026)

The current Ubuntu 24.04 vendor executable is packaged in a DEB with
`usr/bin/AnycubicSlicerNext`, associated vendor libraries, and
`usr/share/AnycubicSlicerNext/resources/build-version.txt` for the *actual*
application version. The Debian `Version` is not the app version (for
example 2.0.06 vs 2.0.0.5). Official historical Orca-derived C++ source retains
CLI entrypoints, but that alone does not prove newer binary CLI behaviour.

The new `.github/workflows/anycubic-official-linux-probe.yml` attempts to
download the official package after reading the exact APT index, verify its
SHA-256, extract with `dpkg-deb --extract`, check native ELF dependencies and
run `--help` with Xvfb. **The first attempted run was blocked before download:
the Anycubic CDN returned HTTP 403 to the GitHub runner.** This is a vendor
distribution/network permission issue, *not* an executable crash. Do not
weaken provenance or pretend the test passed.

A strictly separate diagnostic-only job also tests a SHA-256-pinned
community-repackaged v2.0.0.7 AppImage under Ubuntu 24.04 to answer the
narrow question of Linux CLI feasibility. Its GitHub asset hash establishes
only the community package identity, **not publisher provenance**, and may
not be promoted to the production installer or advertised as an official
Anycubic download.

The host installer currently assumes ELF AppImage extraction. An official
DEB needs a distinct, audited extraction and resource-location adaptation,
a versioned engine-store launcher, CLI acceptance fixtures and activation
approval. Do not substitute a repackaged executable for this process.

### Confirmed Linux CLI feasibility

On GitHub Actions Ubuntu 24.04, the SHA-256-pinned community-packaged
Anycubic Slicer Next **2.0.0.7** AppImage was extracted and its native
`AppRun --help` command completed with **exit 0** using Xvfb. Actual output
advertised `--slice`, `--load-settings`, `--load-filaments`,
`--export-3mf`, `--paint-info`, `--arrange`, and `--ensure-on-bed`.
This is direct evidence the **native CLI executable can start headlessly**,
not evidence of a completed slice, Kobra X feature support or official
distribution provenance.

CI job run: https://github.com/gavrd7/MakerVault/actions/runs/46935073941

Release checksum for the *community package*:
`df56cbca6ff6a2b7c148b03e717e345ec2744285e4b841d7afc83ce8344ab5bf`.

**Do not** add that community checksum to the official engine installer or
mark this fork executable-verified until a SHA-pinned official vendor package
is obtained and end-to-end native slicing fixtures pass.

### Verified actual Kobra X G-code production (isolated diagnostic)

On GitHub Actions Ubuntu 24.04, the same checksum-pinned
community-packaged native 2.0.0.7 executable produced G-code from the
MakerVault `slicer_worker/fixtures/tetrahedron.stl` fixture using **bundled,
exactly resolved version-specific Anycubic presets**:

- `machine/Anycubic Kobra X 0.4 nozzle.json`
- `process/0.20mm Standard @Anycubic Kobra X 0.4 nozzle.json`
- `filament/Anycubic PLA @Anycubic Kobra X 0.4 nozzle.json`

All three preset inheritance chains were resolved from the bundled native
resources. The native command used `--slice 0 --arrange 1 --ensure-on-bed`,
`--load-settings`, `--load-filaments`, `--outputdir`, and `--export-3mf`.
The command exited **0** and generated G-code containing G1 movements.

CI run: https://github.com/gavrd7/MakerVault/actions/runs/46935204140

One diagnostic was logged: `calc_exclude_triangles:Unable to create exclude
triangles`. It was nonfatal for this simple fixture, but must be investigated
if it occurs on larger plates, modifiers or painted models. This result
establishes **native single-material CLI feasibility**, not verified physical
Kobra X printing, production-signed distribution or overall feature parity.


### Shared MakerVault integration progress (December 2, 2026)

The development branch now includes an independently identified
`anycubicslicernext` runtime in the **existing** engine registry and authenticated
client/worker transport. The worker uses the same Orca-family runner but passes
an explicit `native_family="anycubic"` variant; its command maps the native
`--slice 0 --ensure-on-bed` syntax observed in a real 2.0.0.7 slice rather than
altering existing OrcaSlicer commands. The backend resolves the exact selected
engine/version's native JSON preset inheritance, validates ownership/digests,
and uses the shared worker transport and output processing. Advanced 3MF,
painting and multi-material requests **remain blocked on the active worker
API** until their own real native fixture and audit contracts pass; these
safeguards are deliberate, not permanent design limitations.

The host installer recognizes Anycubic for **existing verified version
activation/uninstallation** using the shared engine store. It does NOT advertise
or silently install a community-repackaged AppImage. A new helper
`slicer_worker/anycubic_native_staging.py` prepares a relocatable candidate
from an independently hash-verified official DEB extraction, preserving
upstream ELF, libraries and native resources. This is a staging component,
not an approved installed binary or automatic updater.

Genuine runner acceptance and end-to-end installed-worker launch still need
to pass with the same official binary under the existing container's
network-blocking seccomp sandbox.

### Native four-material extrusion evidence

On the **unapproved diagnostic-only** community-packaged 2.0.0.7 native
executable, four bundled Kobra X PLA-family presets loaded and an offline
four-STL native CLI job exited zero. Generated G-code was 1,173,890 bytes
and contained native `T0`–`T3`. The shared MakerVault
`slicer_worker.material_gcode_audit.verify_multi_material_output` subsequently
verified real XY positive-E deposition for **all four logical tools**,
not merely T commands.

Evidence: https://github.com/gavrd7/MakerVault/actions/runs/46939439962

This does not yet prove each material extruded inside the correct source
model, the directional purge settings were honoured, or Kobra X/ACE Gen 2
physical bay mapping and printer submission. The integration remains draft.


### Shared worker qualification follow-up

A real 2.0.0.7 native CLI run reached MakerVault's shared worker
and wrote exactly three output files:
`plate_1.gcode`, `plate_1.gcode.metadata` and `result.json`.
The original Orca-family output filter rejected the Anycubic-specific
companion metadata despite successful native G-code generation. The worker
now accepts that companion **only for the Anycubic runner variant**,
only when named for the exact single generated `plate_N.gcode`, as a regular
non-symlink file and at most 1 MiB. It never uploads, reads or executes the
companion. Orca output filtering stays unchanged.

The official Kobra X native presets contain inert post-process declarations.
MakerVault's import, inheritance resolver and worker scratch profile parser
now permit only truly empty script fields for Anycubic, and strip them before
execution. Nonempty scripts remain forbidden. This corrects a real native
profile compatibility issue rather than granting arbitrary command execution.

A new four-object native 3MF fixture uses distinct one-based native extruder
assignments and MakerVault's strict metadata/3MF parser. The accompanying
G-code audit requires correct positive-E movements inside *each* model's
source footprint; generic T0-T3 changes or purging alone are insufficient.
**This fixture is still research-only and cannot yet authorise Anycubic
multi-tool 3MF jobs in production.**

The official-DEB candidate staging helper preserves the vendor's complete
`usr` runtime content and relocates the original resources under a fixed,
non-executable installation layout; no vendor slicer compilation occurs.
A separate version-bound catalogue reader resolves machine, process and
filament presets from the **actual installed runtime**, including newer
Kobra X presets absent from the older public source tree. It validates
application version, vendor index identity and exact per-result file SHA-256,
reading a bounded result page rather than the entire preset library.
Frontend profile-browser transport and installation are still to be wired
after the official package provenance gate is resolved.

The most recent workflow head is subject to new CI tests and must not be
treated as accepted based on older passing runs.

### Verified-package installation preparation

The candidate staging path now includes `stage_verified_official_deb()`:
it first checks the previously downloaded DEB's exact SHA-256 and control
metadata with `inspect_official_deb`, uses only `dpkg-deb --extract` to
unpack package data into a disposable private directory, and prepares a
complete, unchanged vendor runtime. It **does not execute DEB maintainer
scripts, install system packages, activate an engine, verify publisher
signatures, or grant printer connection permissions**.

The native application version is read from
`resources/build-version.txt`, not inferred from the Debian package's
independent version string. Existing version management and rollback can be
connected once independently verified official publisher metadata and a
real official-binary acceptance pass are available. This is preparation,
not evidence of working automatic downloads.


### Installed-native profile browsing and user workflow

The existing slicer profile browser now routes Anycubic Slicer Next to the
optional installer container's **authenticated, fixed-origin, read-only**
`POST /native-profiles` endpoint. It does not fetch profiles from the stale
public source tree or accept a user-specified external path or URL.

The server first verifies the locally installed Anycubic application version
and original executable SHA-256 against the approved engine-store identity.
Only then may it enumerate an exact-version vendor index, inspect a bounded
page of machine/filament/process presets, or retrieve one exact named preset
and its bounded full native inheritance chain. It refuses circular,
ambiguous, cross-version, missing or executable-script parent presets.
Each returned file is independently digest-checked at both the isolated
installer boundary and backend import boundary. Profiles are stored as
owner-scoped **candidates**, with identical same-release hashes enforced on
re-import; no automatic approval or printer command is implied.

The existing UI can show installed official Anycubic machine selections,
import their parent profiles transactionally, check lineage, validate
native Kobra X build geometry and supported bed surfaces, save safe custom
process presets, and run the same administrator-controlled test-slice
approval used by other engines. An explicitly installed, trusted official
Anycubic DEB is still required for any of this to become live: as long as
the publisher CDN is unavailable and no official binary has passed
qualification, profile discovery will fail closed rather than falling
back to arbitrary mirrored resources.

### Real native 3MF incompatibility and exporter qualification

The actual 2.0.0.7 binary reports MakerVault's generic Orca-family 3MF
as containing no objects (native CLI exit 250), even though it passes
MakerVault's bounded structural validation and has four valid meshes.
A directly exported Anycubic 3MF contains additional
`3D/Objects/*.model` resources, internal `3D/_rels` relationships and
publisher project metadata. Reusing generic Orca metadata is **not**
sufficient. All Orca, Snapmaker and Elegoo native 3MF paths remain unchanged.

Research scripts now compare an Anycubic-generated 3MF to MakerVault's
exported project, test direct re-import of the vendor's project, and attempt
a separate **four-STL, four-tool native 3MF export/re-import** using the
checksum-pinned experimental executable. This deliberately does not
advertise full multi-material support, paint parity, trusted model placement,
purge safety or physical ACE slot routing until actual tool-local deposition
and intended model assignments pass the real G-code audits.

The Anycubic publisher's 2.0.0.7 release notes also document updated Kobra X
flushing volumes and additional filament presets:
https://wiki.anycubic.com/en/software-and-app/new-page-anycubic-slicer-beta%28orca-version%29/anycubic-slicer-next-%28orca-version%29-update-record
This makes precise application-version-bound native profiles and model-
appropriate flushing matrices essential rather than optional.

### CI result status

Single-STL native slicing through the shared MakerVault worker, ordinary
worker contract regressions, and four-plain-STL native T0-T3 moving
extrusion have already been reproduced in hosted diagnostic CI. The latest
Anycubic profile IPC, browser, process-edit and native four-tool 3MF
experiments have their own targeted tests but are **not yet fully
qualified** on the latest development commit. PR #227 stays in draft.

### Source-confirmed native project configuration dependency

Anycubic upstream `src/OrcaSlicer.cpp` directly accesses the native project
printer, process and filament preset identities on the Bambu-family 3MF
import path before applying separately loaded presets. Current Orca upstream
guards several of the same accesses. Both upstream `bbs_3mf.cpp` implementations
recognise `paint_color`, `paint_supports`, `paint_seam` and `paint_fuzzy_skin`.
These are source observations, not evidence that all combinations work.

Sources:
- https://github.com/ANYCUBIC-3D/AnycubicSlicerNext/blob/main/src/OrcaSlicer.cpp
- https://github.com/ANYCUBIC-3D/AnycubicSlicerNext/blob/main/src/libslic3r/Format/bbs_3mf.cpp
- https://github.com/OrcaSlicer/OrcaSlicer/blob/main/src/OrcaSlicer.cpp
- https://github.com/OrcaSlicer/OrcaSlicer/blob/main/src/libslic3r/Format/bbs_3mf.cpp

Diagnostic run https://github.com/gavrd7/MakerVault/actions/runs/46979186454
confirmed that the community-repackaged native 2.0.0.7 binary slices a
vendor-generated four-tool project at externally selected fixed model
positions, with correct exclusive source-local tool deposition counts
(609, 599, 599, 598). Removing slice_info.config retained that result;
removing project_settings.config caused exit -11. This establishes a
native configuration dependency, not production approval.

A source-derived minimal project metadata experiment is now in CI. The
production path must derive configuration from the exact validated selected
profiles and convert validated MakerVault geometry into bounded native
component records in private worker scratch. Do not accept arbitrary
vendor project uploads or silently alter placement. The independently
generated project, shared runner conversion, painting and modifiers remain
unqualified until their individual real-binary audits pass. No restrictions
are lifted by these diagnostic results alone.

### 5 December — bounded alternate tower-purge integration

The native firmware-managed stock route still ignores manual directional
volumes. The earlier alternate-route research found that native
`purge_in_prime_tower=1`, matching machine and process multipliers and an
explicit 60 mm tower honour 80–260 mm³ effective volumes on two independent
plain models. The below-range 40 mm³ leg failed. This is not a reason to
claim the full manual-flushing range or physical purge is supported.

MakerVault now has the separate `tower_flush_volume_effect` exact-binary
qualification gate. The official package probe must reproduce the
asymmetric directional and multiplier A/B and pass the same validated
native profile mapping and source-local transition audit used by the worker.
An ordinary stock-flush receipt, legacy runtime version or community
diagnostic cannot enable this feature. The normal official-publisher
provenance and explicit evidence promotion are unchanged.

After review, the Prepare workspace exposes the existing flush editor for
two plain, individually assigned Kobra X 0.4 mm models only. Both ordered
volumes, an explicit multiplier, enabled 60 mm tower and disabled
model/support purge are required. The selected machine/process presets,
tower position and firmware macros remain unchanged on disk. The worker
creates private copies and independently validates the active binary SHA,
profile, palette, transformed model geometry and each observed mature-print
tool transition. Positive moving extrusion tagged Prime tower must match the
effective requested volume within ±10% (minimum 5 mm³), outside both model
footprints and inside the bed. Missing directions, stationary-only extrusion,
wrong volumes or a model-overlapping tower reject the job before storage.
The normal source-model material audit continues to apply.

This bounded feature is initially **unqualified**: the official DEB/ELF has
not been available for a new native run. Startup/first-layer/end firmware
priming, low-volume requests, other tower widths, arbitrary multi-material
or painted combinations, and physical printer/ACE operations remain
unqualified. The full offline readiness check still requires the separate
stock flushing, multiplier, all capacity and combined feature legs; a
bounded alternate-route pass cannot hide an unresolved defect. PR #227
remains open/draft.

The independently verified two-model support shape also no longer depends
on a hardcoded 2.0.0.7 version or a generic all-combinations receipt.
The exact active binary must have the dedicated independent-support
receipt; the same disjoint four-tool, two-source, manual-enforcer
shape and per-model support/deposition audits remain mandatory. A failed
painted-negative or unrelated combined fixture still blocks that respective
feature, but cannot mask a successful independently qualified support shape.
