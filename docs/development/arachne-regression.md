# Shared Arachne regression diagnostics

This is offline regression tooling, not a MakerVault slicing preference,
engine-registration change, or production qualification gate. No G-code is
sent to a printer. The fixture is original and generated from source; no
third-party STL is embedded.

## Upstream evidence (28 December 2026)

| Engine | Upstream evidence | Native status |
|---|---|---|
| OrcaSlicer | [#18675](https://github.com/OrcaSlicer/OrcaSlicer/pull/18675) merged and [2.5.5](https://github.com/OrcaSlicer/OrcaSlicer/releases/tag/v2.5.5) released with correction | 2.5.4-mv1 and 2.5.5 original fixture in both modes; upstream coupon old/new Arachne reproduced below |
| Bambu Studio | [#13832](https://github.com/bambulab/BambuStudio/issues/13832) reports overlapping infill in 2.9.2.65; [#13884](https://github.com/bambulab/BambuStudio/pull/13884) open | Pending exact-binary review |
| PrusaSlicer | [#11607](https://github.com/prusa3d/PrusaSlicer/issues/11607); [#16582](https://github.com/prusa3d/PrusaSlicer/pull/16582) open | Pending exact-binary review |
| CuraEngine | [#2457](https://github.com/Ultimaker/CuraEngine/pull/2457) open | Pending; fixed/classic baseline may not be available on Cura 5.x |
| Creality Print | Derivative relationship alone does not show affectedness | Not tested |
| Snapmaker Orca | Derivative relationship alone does not show affectedness | Not tested |
| Elegoo Slicer | Derivative relationship alone does not show affectedness | Not tested |
| Anycubic Slicer Next | Derivative relationship alone does not show affectedness | Not tested |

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
   and all other relevant overrides. For an engine with a classic wall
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
  deposition instead of travel Z hops. The script rejects arcs, numbered
  G-code and volumetric extrusion; disable those options for these tests.
  Firmware retract macros are not interpreted; implicit moves are not counted.
- Per-layer and per-tool deposited filament length and inferred volume from
  supplied filament diameter. Recognised feature comments split wall,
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
  region, coordinate mode and layer schedule; users must verify matching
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
reuse licence was not established. #285 owns exact Orca native qualification.
No physical print was run.

The path-filtered CI workflow validates fixture generation and synthetic
G-code parsing on future changes. It deliberately does not download eight
large binaries for every PR or grant production qualification. Native evidence
must be collected per exact binary/version/profile.
