# Snapmaker Orca — native MakerVault engine integration

Status: **draft PR #218 — real U1 native STL, 3MF, independent process settings and two/four logical tools pass offline G-code tests. Feature parity and physical printer submission are not complete.**

## Integration architecture

Snapmaker Orca is a distinct `snapmakerorca` engine identity using the official
`Snapmaker/OrcaSlicer` 2.4.1 executable and its native machine/process/filament
presets. No C++ rebuild, upstream source modification or competing slicer UI.

The shared MakerVault infrastructure owns the workflow: authenticated profile
import and inheritance; model selection, placement, rotations and per-object
process settings; 3MF encoding; native colour/material palette preparation;
process/bed configuration; thumbnails/G-code preview; isolated slicer worker;
engine installation/rollback; desktop and mobile workspaces.

**Safety:** Native G-code generated using this fork remains offline-only.
`printer_gcode_submission` rejects both upload and print. Passing a CLI
acceptance fixture never authorizes physical U1 toolchange commands.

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
- Independent physical upload and print rejection for experimental output

## Remaining feature-parity gates

The following tools remain editable in saved MakerVault projects but **must
not silently disappear during slicing**. Real exact-v2.4.1 Snapmaker 3MF and
G-code evidence is still required before enabling each native route:

- Split-surface colour painting, native paint swatches and four-tool
  combinations, including correct material-specific deposition
- Native support, seam and fuzzy skin painting, variable Z layers
- Positive parameter modifier/negative volumes and mixed modifier operations
- Prime tower positioning, wipe/flush matrices and U1 changeover behaviour
- More than four tools (only when a selected future machine and genuine
  matching native fixture provide support)
- Desktop/mobile and profile-workflow end-to-end tests, full cross-engine
  regression tests, large/mixed bed and preview qualification
- Printer-specific firmware toolhead semantics and actual printer submission

The Snapmaker modifier A/B diagnostic reuses the existing MakerVault native
modifier fixture builder and `slicer_worker.modifier_acceptance_probe`. A
passing test is diagnostic until native structural and deposition audits meet
the production feature gate. **Never remove the offline printer-submission
block to make the editor report parity.**

## Development strategy

Reuse and translate existing MakerVault interface data to upstream-native
Snapmaker preset fields and 3MF/G-code conventions. Prefer an exact real
fixture for each feature; do not recreate Snapmaker Orca, hard-code a
particular printer as a global UI limit, or alter working engine behaviour.
Keep this PR in draft until feature parity is demonstrated.

### Positive modifier A/B diagnostic (not production approval)

The official unchanged Snapmaker Orca 2.4.1 executable also passed the existing
`slicer_worker.modifier_acceptance_probe` using a MakerVault-generated cube,
native single-material U1 profiles and four different bounded 3MF files.
Measured central-region positive-E deposition increased by a factor of **2.717**
for a 50%-density modifier, while the unaffected control region remained at
**1.000×**. Moving the modifier to the lower region reversed the affected
region; placing both modifiers changed both independent regions. This was
genuine G-code evidence from GitHub Actions, not an assertion about XML alone.

The **production modifier and negative-volume gates remain closed** until the
real native path is proven through the production structural marker and
`audit_modifier_positive_e`, including independent/subtracted volumes and
composite/model interactions. Do not enable modifier execution merely from
this research probe.
