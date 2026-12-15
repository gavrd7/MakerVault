# Creality Print 7.3.1 four-material research
The official Linux AppImage v7.3.1.6378 (checksum pinned in the native Creality plate workflow) on the official K2 Plus 0.4 mm preset slices the offline four-STL candidate. The fixture checks four labelled regions, original per-model placement and positive outer-wall extrusion under the intended T0–T3 tool, not just purge or a tool-change count. It also checks the exact four colour values.

This does not qualify production slicing or physical CFS. The stock K2 Plus G-code fails the unchanged rectangle bounds audit. The audit's tokeniser can omit adjacent axis words, creating a spurious stale Y=378 reading; separately, the stock startup macro really emits six positive XY extrusion moves at Y=-1 for the prime line. Neither issue is a reason to widen the trusted model rectangle. The stock K2 (non-Plus) profile does not explicitly enable the multicolour method and fails the existing native preset gate; the proof is not transferable to it. No printer was contacted.

The same checksum-pinned binary also passed the seven-position single-material checks on stock K1 and K2. The four-material fixture separately asserts that the original bundled non-Plus K2 is rejected for missing explicit CFS mode before the CLI starts. No machine capability is inferred or inserted.

The same exact engine also processed four parts with the original Ender-3 V3 Mega 0.4 mm native profile (inside the stock rectangle), and eight and 16 parts with the original K2 Plus profile. All three additional cases retained their native palette, per-part tool selection, original placement, positive wall deposition and balanced manufacturer purge. The K2 Plus startup bounds failure still applies at each palette size. Existing two-material serialization and production admission remain unchanged.

A separate offline diagnostic with the unmodified standard K2 preset reproduced all four requested model-tool assignments using its older tool-change path. It emitted no `M8200` purge commands and still deposited the stock six startup strokes at Y=-1. The missing `multicolor_method` therefore does not mean a K2 lacks CFS hardware; it means the positive modern-purge test cannot qualify the legacy route. Do not infer or turn on a different machine mode from the number of slots. The K2 Pro and Hi did not pass that diagnostic (unsupported selected bed and no safe tower corner respectively); neither result rules out other verified native configurations.

The fixture is isolated from request admission. Do not use its option to advertise ordinary four-material slicing until production bounds, native purge, explicit owned CFS tool binding, and worker validation are independently qualified.

## Native provenance and next qualification gate
Creality lists up to 16 colours with four CFS units for the [K2 family](https://www.creality.com/products/k2-series). Hardware capability is not the same as app-side qualification. The [exact K2 Plus v7.3.1 nozzle preset](https://github.com/CrealityOfficial/CrealityPrint/blob/v7.3.1/resources/profiles/Creality/machine/Creality%20K2%20Plus%200.4%20nozzle.json#L58-L61) supplies both `machine_start_gcode` (the literal `G1 X150 Y-1` purge lead-in) and explicit `multicolor_method`. The [K2 non-Plus nozzle preset](https://github.com/CrealityOfficial/CrealityPrint/blob/v7.3.1/resources/profiles/Creality/machine/Creality%20K2%200.4%20nozzle.json#L50-L65) likewise includes its own Y=-1 prime path, but K2 must not inherit K2 Plus's capability. The existing native purge audit also recognised 33 balanced flush sections in the observed K2 Plus output; that is not a substitute for physical feeder qualification or movement bounds.

A possible follow-up is to recognise only the exact generated startup prime sequence for an independently hash-verified manufacturer profile and engine version after proving that trajectory is within the manufacturer's supported physical priming region (not the printable model rectangle). Such a recogniser must bind to an original immutable machine macro, prove the startup phase and exact move order/limits, reject custom or changed macros and all extra off-bed positive deposition, and continue applying the corrected strict audit to every ordinary toolpath move. Also retest the existing two-filament path first: the uncorrected audit accepted the stock K2 two-filament fixture, but an adjacent-axis tokeniser correction exposes its pre-existing vendor prime-line extrusion. A global tolerance increase, comment-only matching, or exempting all pre-object moves is not appropriate.


## Strict bounds and physical travel evidence

The research audit now reads adjacent axis words independently and checks
extruding arcs as well as linear moves. It separates pre-layer from toolpath
extrusion with no admission exception. On the exact 7.3.1 K2 Plus profiles it
matches the six OEM Y=-1 strokes by original start-macro checksum, bed size,
exact move sequence and position before the first layer. The original 16-tool
automatic tower has real out-of-bed extrusion **after** the first layer starts,
and must not inherit the startup classification. An 80 mm reservation chooses an inward tower
anchor for the isolated 16-tool fixture and eliminates its toolpath violations while leaving the six stock startup
strokes unchanged. Four and eight tools have no post-startup violations in
this fixture; the Ender-3 V3 Mega case has neither kind of violation.

The Creality-published [K2 Plus F008 configuration](https://github.com/CrealityOfficial/K2_Series_Klipper/blob/bc0a52078ace1e4d82995e396b38457b9f441024/config/F008/printer.cfg#L78-L89)
and [260 mm-family F021 configuration](https://github.com/CrealityOfficial/K2_Series_Klipper/blob/bc0a52078ace1e4d82995e396b38457b9f441024/config/F021_CR0CN200400C10/factory_printer.cfg#L78-L89)
both declare a Y travel minimum of -10 mm. Their official macro configurations
use nominal Y maxima of [350 mm](https://github.com/CrealityOfficial/K2_Series_Klipper/blob/bc0a52078ace1e4d82995e396b38457b9f441024/config/F008/gcode_macro.cfg#L8)
and [262 mm](https://github.com/CrealityOfficial/K2_Series_Klipper/blob/bc0a52078ace1e4d82995e396b38457b9f441024/config/F021_CR0CN200400C10/gcode_macro.cfg#L8)
respectively. This corroborates the manufacturer startup macro's intended travel
outside the model rectangle; it does not declare arbitrary extrusion in that
region printable or verify another firmware revision or an individual printer.
