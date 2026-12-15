# External 3MF project import

**Open project (.3mf)** reads a portable slicer project into the existing MakerVault workbench. **Add models** still adds flattened geometry to the active plate. Projects exported by MakerVault keep their existing round trip, including their portable metadata and paint sidecars.

## Format audit

| Engine | Native project evidence | MakerVault translation |
| --- | --- | --- |
| [OrcaSlicer](https://github.com/OrcaSlicer/OrcaSlicer/blob/main/src/libslic3r/Format/bbs_3mf.cpp) | BBS JSON settings, XML model/part/plate configuration and mesh/facet attributes | Shared BBS adapter |
| [Bambu Studio](https://github.com/bambulab/BambuStudio/blob/master/src/libslic3r/Format/bbs_3mf.cpp) | BBS project and model settings; numbered material channels and plate instance IDs | Shared BBS adapter |
| [Creality Print](https://github.com/CrealityOfficial/CrealityPrint/blob/master/src/libslic3r/Format/bbs_3mf.cpp) | BBS family, with Creality-specific metadata; also [legacy Slic3r geometry/config support](https://github.com/CrealityOfficial/CrealityPrint/blob/master/src/libslic3r/Format/3mf.cpp) | BBS or legacy adapter, based on archive contents |
| [Snapmaker Orca](https://github.com/Snapmaker/OrcaSlicer/blob/main/src/libslic3r/Format/bbs_3mf.cpp) | BBS-style plate metadata, object materials and filament colour arrays | Shared BBS adapter |
| [Elegoo Slicer](https://github.com/elegooofficial/ElegooSlicer/blob/main/src/libslic3r/Format/bbs_3mf.cpp) | BBS-style project and facet colour encoding | Shared BBS adapter |
| [Anycubic Slicer Next](https://github.com/ANYCUBIC-3D/AnycubicSlicerNext/blob/main/src/libslic3r/Format/bbs_3mf.cpp) | BBS-style online repository source; publisher binary parity not assumed | Shared BBS adapter where recognised |
| [PrusaSlicer 2.9.7](https://github.com/prusa3d/PrusaSlicer/blob/version_2.9.7/src/libslic3r/Format/3mf.cpp) | Slic3r key/value config, object and volume face ranges, and MMU facet attributes | Global scalar aliases; disjoint printable ranges and colours |
| UltiMaker Cura [workspace writer](https://github.com/Ultimaker/Cura/blob/main/plugins/3MFWriter/ThreeMFWorkspaceWriter.py), [mesh reader](https://github.com/Ultimaker/Cura/blob/main/plugins/3MFReader/ThreeMFReader.py) | Global/extruder stacks and named containers, recent UCP global settings, zero-based object extruder references | Explicit global candidates and classic global stack references; named profile hints and advisory object channels |

The sources establish structure and intent, not round-trip parity with every installed desktop binary. A compatible extension is not a guarantee that every file saved by a fork imports.

## What is preserved

- [3MF Core](https://github.com/3MFConsortium/spec_core) build items, model units and placement, plus [Production extension](https://github.com/3MFConsortium/spec_production) references to internal model parts. Instances have independent plate positions; identical local STL geometry can share a private source. Rotation, reflection and scale are baked into each mesh; a mirrored transform reverses face winding. Subsequent MakerVault transforms remain editable.
- Numbered BBS plates and named printable parts, plus source part relationships as MakerVault assembly groups. Plate-local placement is kept where the source origin is known; other plates are centred as a group without changing model-to-model spacing. A source model intersecting Z=0 from below is rejected rather than clipped or lifted silently. MakerVault does not treat overlapping coarse envelopes within one assembly as an inter-object collision. Other models, bed boundaries and prime tower checks still apply; native slicer validation is unchanged.
- Uniform material colours, supported flat face colours and native whole-facet colour states where a valid swatch exists. Supported face data is converted to fingerprinted MakerVault surface regions. Paint and object swatches are visual/portable until explicitly mapped to verified filament tools; source indices never imply physical bay numbers. Choose loaded slots in the import review for model-level assignments.
- Reviewed values for layer height, first-layer height, wall count, top/bottom layers and sparse infill. Apply only against existing compatible profile controls. Creality and Bambu use a separate custom process preset rather than passing unsupported session overrides. Cura requires its existing signed profile/nozzle eligibility. Archive profile names are catalogue search hints; the operator chooses the official result before downloading.

## What still needs review

Embedded G-code, post-processing, native machine/preset stacks, unmapped profile properties, per-object process overrides, modifier and negative solids, unsupported or subdivided paint, gradients and textures are not carried across. The preview surfaces dropped features. Never print an imported project before reviewing the plate, material mapping and final toolpath.

This importer is deliberately bounded: the archive is read without extraction, external relationships or DTDs; existing upload/storage limits apply alongside decoded size, file, face, patch, component and plate limits. The preview writes nothing. Confirmation is short-lived and bound to the exact file and authenticated owner. Converted assets use private storage and existing STL/draft validation. No job is queued or sent to a printer by the import.

Regression coverage includes source-shaped ZIP fixtures and native MakerVault round trips. Real exports and output comparisons on each installed engine remain the acceptance gate for any stronger compatibility claim.
