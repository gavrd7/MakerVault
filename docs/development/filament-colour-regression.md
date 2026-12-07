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

## Creality Print 7.3.1 offline regression

Run `python scripts/check_creality_filament_colours.py /path/to/squashfs-root` with the extracted official 7.3.1 AppImage, verified against the SHA-256 pin in `.github/workflows/native-modifier-creality.yml`. This uses the normal Creality worker with a generated cube and the release's K2 0.4 mm, 0.20 mm Standard and CR-ABS presets. The fixture intentionally seeds the stale orange value.

- Single tool: even after applying the black job-local preset, the pinned binary emitted orange for this fixture. The generated-comment correction yields logical T0 / ABS / black to the same analyser the print dialog uses. Executable lines were identical across both native slices and after the comment correction.
- Two tools: the native Creality 3MF path produced black T0 and gold T1 in logical order for the fixture's non-consecutive bay references. Unused native palette entries were ignored by submission analysis.
- No printer was contacted. Real CFS bay detection and physical print-start are not validated by this probe. Other native engines require their own fixtures; a passing shared test is not a claim of native validation.

## Stale saved swatches in multi-filament projects

Bambu Studio and Creality Print validate saved model/paint swatches before packaging their native projects. Where the bound bay has a valid loaded colour, use that colour when checking saved swatches for conflicts. This does not change the bay/tool binding, facet assignments, or material settings. A different bay's colour, an unreadable bay colour, or no loaded colour cannot resolve a conflict; those jobs still fail closed. Both adapters use the same loaded-colour snapshot later used for G-code metadata.

## Print dialog and staging check

The mapped CFS dialog only suggests a unique material-and-colour match from a fresh CFS snapshot. If two bays match, two tools compete for a bay, or the snapshot is stale, the unresolved slots stay unassigned. Manual material-compatible choices still work, but two tools cannot submit the same bay. The server keeps its independent mapping and freshness checks.

On a staging build of this PR, load black ABS in 1C, re-slice a saved reproduction with Creality Print, and open **Print** with mapped CFS slots. Confirm that the used filament is black ABS and bay 1C is suggested. Do not confirm or start the print. Older saved G-code is deliberately not recoloured.


## Staging UI regressions

- In **Prepare → Loaded printer filaments**, pick a slot that has no assigned preset. Check **Find official profiles** both in the slot list and under **Profile**. Look for results from the selected engine and exact release. For the K2 with Creality Print 7.3.1, a CR-ABS search should include **CR-ABS @Creality K2 0.4 nozzle**. Use **Import & assign** and check that the selected profile is remembered only for that slot and engine release. Anycubic uses the verified installed vendor catalogue; some engines or printers may not publish a matching preset.
- Switch engines, keeping the same registered K2. The artwork from the selected official profile takes priority. Creality Print 7.3.1 publishes K2 bed geometry but no K2 surface texture, so use the already attributed K2 artwork for the exact 260 × 260 mm model. Printers with neither verified native artwork nor an exact bundled match keep the MakerVault plate. Check the displayed attribution after switching. Artwork has no effect on fit checks, slicing, or physical plate selection.

For the K2, switch between OrcaSlicer and Creality Print in **Prepare → Isometric**. Both use the same standard MakerVault body and rim beneath the artwork. The published bed STL may still be available through the profile API, but it is not substituted for the standard viewport plate. Check that the 260 × 260 mm printable area and the selected artwork remain visible. No slice or print is needed.
