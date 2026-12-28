# Shared Arachne regression diagnostics

This is offline regression tooling, not a MakerVault slicing preference,
engine-registration change, or production qualification gate. No G-code is
sent to a printer. The fixture is original and generated from source; no
third-party STL is embedded.

## Upstream evidence (28 December 2026)

| Engine | Upstream evidence | Native status |
|---|---|---|
| OrcaSlicer | [#18675](https://github.com/OrcaSlicer/OrcaSlicer/pull/18675) merged and [2.5.5](https://github.com/OrcaSlicer/OrcaSlicer/releases/tag/v2.5.5) released with correction | 2.5.4-mv1 and 2.5.5 original fixture in both modes; upstream coupon old/new Arachne reproduced below |
| Bambu Studio | [#13832](https://github.com/bambulab/BambuStudio/issues/13832) reports overlapping infill in 2.9.2.65; [#13884](https://github.com/bambulab/BambuStudio/pull/13884) open | Original fixture both modes native 2.9.2.65; original #13832 reproduction pending |
| PrusaSlicer | [#11607](https://github.com/prusa3d/PrusaSlicer/issues/11607); [#16582](https://github.com/prusa3d/PrusaSlicer/pull/16582) open | Exact signed 2.9.8 original fixture both modes in hosted restricted worker; upstream reproduction pending |
| CuraEngine | [#2457](https://github.com/Ultimaker/CuraEngine/pull/2457) open | Cached native CuraEngine 5.14.0 original fixture only; 5.14.1 and upstream reproducer pending; fixed/classic baseline unavailable |
| Creality Print | Derivative relationship alone does not show affectedness | Native pre-release 7.3.4.6469 original fixture both modes; stable versions not tested |
| Snapmaker Orca | Derivative relationship alone does not show affectedness | 2.4.3 original fixture both modes; no reproduction |
| Elegoo Slicer | Derivative relationship alone does not show affectedness | Official 1.5.3.5 CC2 original fixture both modes; material discrepancy needs review |
| Anycubic Slicer Next | Derivative relationship alone does not show affectedness | Official and community 2.0.0.7 original fixture both modes, offscreen research only |

The patch addresses reversed even-width Arachne line assembly, not every
infill defect. Do not conflate it with separate Arachne regressions.

## Reproduce

1. Generate a new STL using the deterministic fixture:

   ```bash
   python3 scripts/arachne_regression.py fixture /tmp/arachne-fixture.stl
   ```

   SHA-256: `5e54fd051551a152cefa07868cb93fb79c677645ede503535ca45889d57dd421`.
   The 4 mm high coupon includes a joined spine and narrow/tapered ribs,
   variable-width crossing ribs, and a triangular-lattice honeycomb perforated
   with four hexagonal holes. The oriented-edge manifold unit test checks
   every mesh edge. Original fixture is an exploratory geometry; absence of
   an anomaly is not proof that the specific upstream issue is fixed.

2. Slice with the exact admitted engine binary in an isolated engine store or
   offline CLI, using a flattened matching printer, filament and process
   profile, 0.4 mm nozzle, 0.2 mm layer height, two walls, no supports, no
   adaptive layers, no arc fitting, no post-processing and no printer
   submission. Record binary and fixture hashes, profile identities/hashes,
   engine version, bed placement, nozzle, filament diameter, wall generator
   and all other relevant overrides. Supply the hashes using `--fixture-sha256`
   and `--profile-sha256` (the profile hash should exclude only the wall-generator
   setting for matched Arachne/Classic comparisons). For an engine with a classic wall
   generator, export Arachne and classic outputs with the only difference
   being that setting. For released-fix qualification, compare Arachne before
   and after in the same engine independently of classic. Do not silently
   substitute another mode when unavailable; label that comparison unsupported.

3. Use the same profile identifier for settings identical except for mode;
   use matching model placement and layer schedule:

   ```bash
   python3 scripts/arachne_regression.py audit old.gcode --engine orcaslicer \
       --version 2.5.4-mv1 --profile K1-0.20-verified --mode arachne > old.json
   python3 scripts/arachne_regression.py audit new.gcode --engine orcaslicer \
       --version 2.5.5 --profile K1-0.20-verified --mode arachne > new.json
   python3 scripts/arachne_regression.py compare old.json new.json > comparison.json
   ```

   Use the exact engine identifier accepted by `--engine` (all eight listed in
   the help). Optionally pass `--region XMIN YMIN XMAX YMAX` in final bed
   coordinates; only whole segments in that rectangle are attributed to it.
   For multi-extruder firmware which maintains absolute E separately per
   physical tool use `--tool-e per-tool`; otherwise use shared E coordinates.
   Inspect warnings and confirm the dialect before interpreting quantities.
   The tool defaults to excluding movements before a recognised layer marker.

4. Check the local spike signals, per-feature filament and near-coincident
   wall/solid infill paths for each layer. Inspect G-code preview and
   compare affected layers with identical wall paths in the fixed version.
   Compare material metadata (recognised mm/m forms) against measured XY
   deposition, remembering that firmware priming, unretraction and purge
   routines can contribute to consumption without printing the model.
   A mismatch is a diagnostic, not a failed estimate without independent
   explanation. Attach JSON and binary/fixture/profile identities to native
   qualification work. Physical printing is a separate test.

## What the diagnostics measure

- Linear G0/G1 with absolute/relative XYZ and explicit M82/M83 E, logical
  G92 offsets, tool selection, per-tool retraction debt, and actual Z at
  deposition instead of travel Z hops. The script tracks non-extruding arc endpoints (including helical travel) and rejects extruding arcs, numbered
  G-code and volumetric extrusion; disable those options for these tests.
  Firmware retract macros are not interpreted; implicit moves are not counted.
- Per-deposition-plane and per-tool deposited filament length and inferred volume from
  supplied filament diameter. Reports separate total deposition planes (including
  priming) from planes with recognised model labels. Recognised feature comments split wall,
  solid infill, infill, other model, non-model and unknown paths.
- A conservative near-parallel centreline coincidence detector (within
  0.055 mm, direction within 3 degrees, overlapping at least 0.3 mm and at
  least half the shorter path). Pair overlap length is summed, **not**
  equivalent to duplicated material volume or exact bead intersection area.
  Legitimate transitions and split paths can be flagged; small partial
  overlaps can be missed. Cura FILL is ambiguous and not re-labelled solid.
- Neighbor-layer extrusion spike >25%, a review signal rather than proof
  of over-extrusion. Natural skin transitions and geometry changes matter.
  Comparing reports requires matching engine, profile token, diameter,
  region, coordinate mode, optional fixture/settings hashes and layer schedule; users must verify matching
  fixture, profile hashes and other settings separately.

## Local evidence

The generated fixture ran successfully through the MakerVault real Orca CLI
worker wrapper in the 2.5.4-mv1 and official 2.5.5 versions, using identical K1
stock flattened 0.20 standard process with only wall generator switched.
Both versions returned 20 layers. Arachne deposited 287.11172 mm (engine:
287.11 mm) and classic 275.89270 mm (engine: 275.89 mm), zero near-coincident
wall/solid pairs in both modes. This fixture did **not** reproduce the specific
known Orca defect, and that is not evidence of unaffectedness.

A separate local analysis of the exact upstream coupon from #18675 using
2.5.4-mv1 and 2.5.5 with matched K1 profiles reproduced the reported pattern:
for affected layers Z=0.8 through 1.8, 7.657 mm less solid infill at each layer
in 2.5.5, unchanged wall filament, and removal of 177.48 mm of near-coincident
wall/solid pair-centreline length. Other affected layers were also present.
The original upstream attachment is not redistributed because its explicit
reuse licence was not established. For authorised local reproduction, obtain
the coupon attachment from #18675 and verify archive SHA-256
`f3e2e46c64fb42c3b87595801b3dca43d35fc6ddf697731e6dd0446673fa3f8f`
and extracted STL SHA-256
`0356f03351c261336843d6e880b5fc0c0f7bc6c335167f2204e0940ac2d70563`
before use. #285 owns exact Orca native qualification.
No physical print was run.

Other original fixture real native smoke runs used release-local profiles and
disabled extruding arc fitting. Values below are mm of deposited / reported
filament; all had zero detected near-coincident wall/solid pairs on the
exploratory fixture, not proof that the original upstream bug is absent.

| Engine and exact version | Profile | Arachne | Classic | Limitations |
|---|---|---:|---:|---|
| PrusaSlicer 2.9.8 | MK4S 0.4 / 0.20 SPEED | 286.136 / see report | 281.950 / see report | 20 model planes; [hosted signed runtime, JSON reports](https://github.com/gavrd7/MakerVault/actions/runs/52317305615) |
| Bambu Studio 02.09.02.65 | X1 Carbon 0.4 / 0.20 Standard | 394.448 / 395.25 | 383.614 / 384.41 | 20 model planes, one extra non-model deposition plane; some Arachne paths unclassified |
| Snapmaker Orca 2.4.3 | U1 0.4 / 0.20 Standard | 289.603 / 304.60 | 278.353 / 293.35 | 20 planes; first layer 0.25 mm and ~15 mm difference vs total estimate in both modes; investigate priming scope, not an accuracy pass |
| Anycubic Slicer Next 2.0.0.7 community | Kobra X 0.4 / 0.20 Standard | 281.196 / 281.20 | 270.003 / 270.00 | 20 planes; headless offscreen research only |
| Anycubic Slicer Next 2.0.0.7 official | Same Kobra X presets | 281.196 / 281.20 | 270.003 / 270.00 | 20 planes; exact matching output quantities; headless offscreen research only |
| Elegoo Slicer 1.5.3.5 | CC2 0.4 / 0.20 Standard | 278.154 / 454.47 | 267.458 / 443.77 | 20 model planes; ~176.3 mm discrepancy both modes; counting pre-layer XY adds 20.8 mm only, material accounting unresolved |
| Creality Print 7.3.4.6469 pre-release | K1 0.4 / 0.20 Standard | 287.123 / 287.12 | 275.897 / 275.90 | 20 model planes, some Arachne paths unclassified; pre-release only |
| CuraEngine 5.14.0 | Ender-3 0.4 / 0.20, 2 walls, 15% infill | 302.783 / 302.783 | Unsupported | Cached release-manifest-pinned offline engine; does not establish 5.14.1 status |

Native binary provenance: Prusa signed Flathub OSTree commit
`1e56c9157b538e72cbe2ba68ef8207deb7a37faef3c27a1d7bb760d4ff592bfa`;
Bambu official AppImage SHA-256
`7a94fed5e851157dd6ec18877a7657dd6d6407284c592736d3144555ed5bc04c`;
Snapmaker official AppImage SHA-256
`6d87682e140862ebbcbb223d7854f3cc5919ba57d73f12ceeb57668d21407d94`;
Anycubic official DEB SHA-256
`fd6c63718b6dc8aee080562f5697e47570fb6b36db1bd703620a7ddae69713a2`
and community AppImage SHA-256
`df56cbca6ff6a2b7c148b03e717e345ec2744285e4b841d7afc83ce8344ab5bf`
have the same native ELF SHA-256
`18562b63fa9da65d6b8f7dfb7292a2bb5e4fb93a7e704702b93298b957714df4`.
Elegoo official AppImage SHA-256
`7b3b3f08e0d0d51bb472c85865d1be9b0c28385423daba1cb0c3b225d0101afc`.
Creality pre-release official AppImage SHA-256
`0162451c9de4ce579c8c89ac210cced2709cc68da519a88c5677bde81eb97c0a`.
Cached CuraEngine 5.14.0 ELF SHA-256
`30e5f0270ce176e315cfef005614dee8515b9d4be576129de159bd4ea8acce21`.
No production Xvfb evidence for Anycubic, Prusa fixture tested through hosted
restricted worker because local Flatpak unavailable, no 5.14.1 Cura binary,
no native stable Creality fixture evidence yet. The Bambu, Snapmaker and Elegoo unmatched metadata quantities are observations,
not certified material accounting.

The path-filtered CI workflow validates fixture generation and synthetic
G-code parsing on relevant changes. A second job uses the same exact signed
Prusa 2.9.8 installer and restricted network-none worker contract as the
independent #288 candidate qualification. It runs only for the fixture,
parser and workflow paths, with the exact publisher source profile bundle
and both wall generator modes, then uploads JSON evidence. This is not
production feature admission. Native evidence must still be collected per
exact binary/version/profile; the workflow does not download eight large
binaries for unrelated PRs.
