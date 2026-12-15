# Creality Print expanded CFS slicing

The native workflow tests official Linux Creality Print builds **7.3.1.6378**, **7.3.2.6412**, **7.3.3.6461** and **7.3.3.6465** against the same contract. The normal MakerVault **Slice** action admits the following plain-part offline plates with stock 0.4 mm machine presets:

| Machine profile | Qualified count of used CFS slots | Purge evidence |
| --- | ---: | --- |
| Creality K2 | 3–16 | Stock legacy tool changes and coordinated wipe-tower extrusion |
| Creality K2 Plus | 3–16 | Native balanced M8200 purge |
| Creality Ender-3 V3 Mega | 3 or 4 | Native balanced M8200 purge |

Each part remains separate and uses a CFS slot marked loaded on the selected owned printer. Multiple parts may share a slot; unused loaded bays require no profile and do not enter the project. Choose compatible stock filament and process presets, leave the prime tower enabled and reset custom flushing. These counts are qualified configurations, not a claim that every installed printer has that many loaded slots. Imported project colour hints must be mapped to loaded slots deliberately.

The worker checks the native version and the reviewed launcher and native executable checksums, plus exact stock scripts, archive shape, per-part assignments and palette. The output audit requires positive outer-wall extrusion for each labelled part under its assigned logical tool, at the source position. It also rejects post-startup extrusion beyond the bed, including genuine prime-tower overflow. The unchanged stock K2 and K2 Plus startup macro can emit six Y=-1 prime strokes before the first layer; only that exact sequence is separately recognised. The [manufacturer's K2 Plus configuration](https://github.com/CrealityOfficial/K2_Series_Klipper/blob/bc0a52078ace1e4d82995e396b38457b9f441024/config/F008/printer.cfg#L78-L89) and [260 mm-family configuration](https://github.com/CrealityOfficial/K2_Series_Klipper/blob/bc0a52078ace1e4d82995e396b38457b9f441024/config/F021_CR0CN200400C10/factory_printer.cfg#L78-L89) corroborate negative-Y travel for the stock prime path, not a wider printable model area.

The fixture exercises the real worker request decoder and Creality CLI. The same deliberately out-of-bed 16-slot tower is rejected either by Creality itself or by MakerVault’s strict output audit. Tampered profile and auxiliary G-code scripts, out-of-palette tool assignments, unused logical tools and an unqualified engine version are rejected. The four-tool stock legacy K2 test observes 30 balanced transitions; its absence of a modern flag does not imply no CFS support.

**Supervised validation, not physical qualification.** Newly sliced stock K2/K2 Plus output carries an audit receipt for the exact native logical-tool order. Only an explicit, size-bounded mapped print can send it to the matching owned K2/K2 Plus. Fresh live bays and exact G-code bytes are checked before upload and again before starting; an unconfirmed command is never reported as accepted. Old expanded output and Ender-3 V3 Mega remain preview-only. Existing one-/two-material routes are unchanged.

The network protocol uses distinct logical IDs T1A–T4D and physical box/material coordinates, following [OrcaSlicer's Creality print agent](https://github.com/OrcaSlicer/OrcaSlicer/blob/141f84ec4dda5b2c9e393813b4a1486f8526549d/src/slic3r/Utils/CrealityPrintAgent.cpp#L375-L405). A 16-tool software check does not prove that a four-unit physical setup changes feed correctly. K2 Pro, Hi, unreviewed binaries, custom scripts and expanded painted/modifier cases are not qualified by this change.


For a future release, add its publisher AppImage SHA-256 and both extracted runtime SHA-256 values to the shared `slicer_creality_qualification.py` matrix. CI uses that same list for its real-binary checks. Review the full positive and negative runs before merging an entry; version labels alone never grant admission. Update the stock policy only when the new fixture shows a real incompatibility.

An uneven-height, four-part/three-slot K2 fixture covers the native same-tool interlayer tower wipe observed in staging. Creality marks it separately from an actual tool change. It must contain coordinated extrusion inside its own tower markers and cannot change tools, change coordinate modes or satisfy a missing true transition. The stock startup checks, per-part deposition checks, strict bounds and supervised submission checks still apply.

For native XY extrusion arcs the bed audit checks the directed G2/G3 sweep, including cardinal extrema reached by that move, rather than treating a short arc as a whole circle. Closed arcs still cover the whole circle. Unsupported planes, radius-mode arcs and inconsistent I/J centres are rejected. Output messages distinguish a clearly labelled prime-tower violation from a model or unclassified violation without exposing G-code.
