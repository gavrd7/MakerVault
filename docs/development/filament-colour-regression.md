# Filament colour regression

Reported on Creality Print with K2: black CR-ABS assigned to CFS 1C, but submission reports logical filament 1 as orange #F2754E. Orca works in reporter testing. Other engines unverified.

## Investigation

- Trace resolved job palette through native preset, project packaging, worker CLI, emitted G-code and submission parser. The shared JSON override currently only replaces existing colour keys; verify native schema before adding missing keys.
- Check single-slot routing to logical T0 independently of physical bay index. Distinguish actual filament identity from thumbnail-only overrides.
- Compare Creality Print, Orca, Bambu, Prusa, Snapmaker, Elegoo and Anycubic; coordinate Cura coverage with its integration branch.

## Acceptance

- Black ABS with orange native preset yields black metadata and correct matching to 1C; verify raw output and submission analysis, not only thumbnails.
- Test single and multiple tools, nonconsecutive bays, missing colour keys, conflicting swatches and explicit overrides. Preserve material physics, extrusion commands, profile provenance and existing safety gates.
- Do not claim native or physical validation without evidence. Existing saved G-code must not be silently recoloured from current live inventory.
