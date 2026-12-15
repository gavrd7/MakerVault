# Creality Print expanded CFS slicing

The official Linux Creality Print **7.3.1.6378** AppImage is checksum-pinned in the native acceptance workflow. The normal MakerVault **Slice** action admits the following plain-part offline plates with stock 0.4 mm machine presets:

| Machine profile | Distinct parts and loaded CFS slots | Purge evidence |
| --- | ---: | --- |
| Creality K2 | 4 | Stock legacy tool changes and coordinated wipe-tower extrusion |
| Creality K2 Plus | 4, 8 or 16 | Native balanced M8200 purge |
| Creality Ender-3 V3 Mega | 4 | Native balanced M8200 purge |

Each part remains separate and uses a distinct CFS slot marked loaded on the selected owned printer. Choose compatible stock filament and process presets, leave the prime tower enabled and reset custom flushing. These counts are qualified configurations, not a claim that every installed printer has that many loaded slots. Imported project colour hints must be mapped to loaded slots deliberately.

The worker rechecks the native version, exact stock scripts, archive shape, per-part assignments and palette. The output audit requires positive outer-wall extrusion for each labelled part under its assigned logical tool, at the source position. It also rejects post-startup extrusion beyond the bed, including genuine prime-tower overflow. The unchanged stock K2 and K2 Plus startup macro can emit six Y=-1 prime strokes before the first layer; only that exact sequence is separately recognised. The [manufacturer's K2 Plus configuration](https://github.com/CrealityOfficial/K2_Series_Klipper/blob/bc0a52078ace1e4d82995e396b38457b9f441024/config/F008/printer.cfg#L78-L89) and [260 mm-family configuration](https://github.com/CrealityOfficial/K2_Series_Klipper/blob/bc0a52078ace1e4d82995e396b38457b9f441024/config/F021_CR0CN200400C10/factory_printer.cfg#L78-L89) corroborate negative-Y travel for the stock prime path, not a wider printable model area.

The fixture exercises the real worker request decoder and Creality CLI. A former 16-slot tower position produced outside extrusion and remains a rejection case. Tampered profile and auxiliary G-code scripts, duplicate tool assignments and an unqualified engine version are rejected. The stock legacy K2 test observes 30 balanced transitions; its absence of a modern flag does not imply no CFS support.

**Slice and preview only.** This does not qualify physical CFS lane mapping or firmware; MakerVault blocks printer upload and start for this expanded route. Existing one-/two-material routes are unchanged. K2 Pro, Hi, Creality Print 7.3.2, custom scripts and expanded painted/modifier cases are not qualified by this change.
