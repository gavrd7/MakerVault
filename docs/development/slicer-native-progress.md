# Native slicing progress qualification

The worker exposes only numeric progress emitted by a version-audited native FDM CLI. Native percentage describes the engine phase, not time left or whether G-code has been validated and saved. Real print-layer counts are not present in this wire format.

The worker allowlist in `slicer_worker/native_progress.py` follows these exact upstream Linux CLI contracts. Each source emits line-delimited JSON with four numeric fields over an explicitly enabled nonblocking FIFO and installs the FDM slicing status callback:

| Engine | Audited releases and upstream CLI code |
| --- | --- |
| OrcaSlicer | [2.4.2](https://github.com/OrcaSlicer/OrcaSlicer/blob/v2.4.2/src/OrcaSlicer.cpp#L224-L254), [2.5.0](https://github.com/OrcaSlicer/OrcaSlicer/blob/v2.5.0/src/OrcaSlicer.cpp#L309-L340), [2.5.3](https://github.com/OrcaSlicer/OrcaSlicer/blob/v2.5.3/src/OrcaSlicer.cpp#L309-L340) |
| Bambu Studio | [02.08.02.61](https://github.com/bambulab/BambuStudio/blob/v02.08.02.61/src/BambuStudio.cpp#L290-L324), [02.09.01.70](https://github.com/bambulab/BambuStudio/blob/v02.09.01.70/src/BambuStudio.cpp#L295-L325), [02.09.02.62](https://github.com/bambulab/BambuStudio/blob/v02.09.02.62/src/BambuStudio.cpp#L305-L332) |
| Snapmaker Orca | [2.4.0](https://github.com/Snapmaker/OrcaSlicer/blob/v2.4.0/src/Snapmaker_Orca.cpp#L214-L245), [2.4.1](https://github.com/Snapmaker/OrcaSlicer/blob/v2.4.1/src/Snapmaker_Orca.cpp#L214-L246) |
| Elegoo Slicer | [1.5.3.4](https://github.com/elegooofficial/ElegooSlicer/blob/v1.5.3.4/src/ElegooSlicer.cpp#L222-L252), [1.5.3.5](https://github.com/elegooofficial/ElegooSlicer/blob/v1.5.3.5/src/ElegooSlicer.cpp#L222-L252) |

These checks are source qualification and local protocol fixtures. They do not replace observation of live frames from each installed native binary. The worker never forwards native messages or warnings: they can contain model names or other private data.

Other versions and engines retain phase progress without invented percentages:

- Creality Print 7.3.1: neither the [release entry point](https://github.com/CrealityOfficial/CrealityPrint/blob/v7.3.1/src/CrealityPrint.cpp) nor its [separate CLI implementation](https://github.com/CrealityOfficial/CrealityPrint/blob/v7.3.1/src/slic3r/CLI/CLI.cpp) was found to expose the compatible FIFO callback. Requires further exact Linux binary or native output evidence.
- Anycubic Slicer Next 2.0.0.7: publisher [main source](https://github.com/ANYCUBIC-3D/AnycubicSlicerNext/blob/main/src/OrcaSlicer.cpp) has a pipe action, but no corresponding official `v2.0.0.7` source ref was available. Main cannot qualify the installed binary.
- [PrusaSlicer 2.9.7](https://github.com/prusa3d/PrusaSlicer/blob/version_2.9.7/src/CLI/ProcessActions.cpp#L344-L391) attaches the CLI percentage callback to SLA, not the FDM path used here.
- Cura uses a separate CLI transport; do not infer progress from its desktop communication protocol or from output-file growth.
