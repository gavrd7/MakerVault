# MakerVault Slicer

MakerVault Slicer provides a browser-based preparation, slicing and G-code review workspace in your self-hosted MakerVault installation. **MakerVault includes OrcaSlicer, Creality Print, Bambu Studio, PrusaSlicer, Snapmaker Orca, Elegoo Slicer, Anycubic Slicer Next and UltiMaker Cura**, all installed independently through the same verified native engine manager. You can choose an engine without changing the printer's manufacturer: a Creality printer, for example, can use a compatible native profile in more than one engine.

The slicer is **optional to deploy**, but it is part of MakerVault's feature set. Printer inventory, filament and spools, live monitoring, saved G-code and print submission remain available even when the worker is not installed.

For the basic host installation see [Install MakerVault](../getting-started/install.md). This chapter covers slicer setup and everyday use. [Printers and filament](../using/printing.md) and [Models](../using/models.md) cover the related libraries.

## Platform compatibility

**The published MakerVault Slicer container supports Linux AMD64 (x86-64) only.** This refers to the Linux container architecture, not necessarily the host operating system. It can run on x86-64 Linux and on x86-64 Windows or Intel macOS hosts using Docker Desktop with Linux containers (subject to host validation). Native Windows/macOS slicer container images are not provided.

**ARM64 is not a supported native slicer architecture**, including ARM64 Linux servers, Raspberry Pi and Apple Silicon. Docker emulation is not a tested or supported workaround. The **main MakerVault application image** is published for both AMD64 and ARM64, but an ARM64 host cannot run the complete default four-container stack natively while the slicer remains AMD64-only. For ARM64 deployments, the slicer must be excluded or run on a separate compatible AMD64 machine; this release does not provide a tested, supported ARM64-only Compose procedure. Other MakerVault features do not depend on successful slicer startup.

Native ARM64 slicer support may be added in a later release only after verified engine binaries and integration tests are available.

**Prusa Linux distribution:** Stable PrusaSlicer 2.x uses the unmodified upstream application and matching GNOME runtime directly from GPG-verified Flathub OSTree releases. Existing versions are not replaced automatically.

**Prusa 3.0 beta:** The optional `3.0.0-beta1` version is marked beta in Engine Manager. Select it and click **Install**, just like the other engines; no extra services or configuration are required. Because the official beta Flatpak expects fixed desktop resource paths, MakerVault distributes a [reviewed relocatable source build](https://github.com/gavrd7/MakerVault/releases/tag/prusaslicer-3.0.0-beta1-mv1) with corresponding source and notices, and retrieves the signed runtime and material data directly from their publishers. It supports stock single-material STL slicing with compatible stock profiles, 0.4 mm nozzle and limited native process controls. Advanced multi-material, painting, custom presets, multi-plate and direct printer submission remain unavailable in this beta. Use stable 2.x for the full qualified workflow. Installing the beta does not activate it or replace an existing version.

**Prusa-specific qualification:** The integrated native adapter maps the standard MakerVault model, filament, painting, modifiers and G-code controls into Prusa's native 3MF/INI and CLI flows. MMU (single-nozzle material changer) needs native logical tool selection and a verified wipe/prime tower; XL and INDX (independent heads) use their actual profile-derived head counts without an MMU wipe tower. Material colours in thumbnails are display metadata, not a substitute for the actual native tool assignment. The real 2.9.7 binary was exercised on independent painted models, multi-swatch patterns, painted density modifiers and simultaneous colour/support/seam/fuzzy effects. MMU object-specific variable-layer-height plus multiple materials remains blocked because the pinned native binary does not produce valid output for that combination. Actual physical PrusaLink upload/start and tool-pickup behaviour require separate device/firmware verification.

## Release discovery and availability

The engine manager discovers upstream releases in the background and coalesces concurrent refreshes. Verified catalogue metadata is cached persistently and refreshed after provider-specific backoff. An optional GitHub token is configurable in Settings or the engine manager; the environment variable `MAKERVAULT_GITHUB_TOKEN` takes precedence. Anonymous operation remains supported. Previously verified release entries remain available during temporary provider outages; installed engine inventory is reported separately. An unavailable catalogue or worker does not mean engines have been uninstalled.

Use **Refresh** to request a new upstream check (subject to rate limits and a short refresh cooldown). Only releases with an approved Linux AMD64 asset and verified source identity appear as installable; a GitHub release without a compatible download may not appear. Where supported by the publisher distribution, pre-releases appear separately labelled and require explicit selection and confirmation; stable releases remain the default. Pre-releases require an explicit activation even on first installation. Installing a new version never replaces an existing active version automatically.

## Native engine and profile management

Engine installation, activation and removal refresh active versions, capabilities and saved profiles. Official profile search suggests a matching native machine, hides internal parent presets while resolving their inheritance, and prefills the editable printer model filter for filament searches. Generic searches genuine upstream presets.

For a loaded filament without an assigned profile, select **Find official profiles** in the slot list or open the slot’s **Profile** dialog. Search uses the active engine and version. Review the results before choosing **Import & assign**.

When mapping filaments to a Creality CFS, MakerVault suggests a bay only if the job’s material and colour uniquely match a fresh reading from the printer. Review any unassigned bays manually. Re-slice older affected jobs to regenerate the colour metadata; saved G-code is not changed by an upgrade.

Native adapters are shared across compatible installed releases. Exact binary and profile identity, native feature constraints and per-job output audits still apply; evidence from an earlier release is not proof of hardware or later-release compatibility.

### Choose the fitted build plate

When you select a printer profile, MakerVault selects its declared build-plate default for OrcaSlicer, Creality Print, Bambu Studio, Snapmaker Orca, Elegoo Slicer and Anycubic Slicer Next. The same printer can have a different default in another engine or release. Check **Build plate** against the surface actually fitted to your printer. You can change it to another available surface; the selected filament must provide temperatures for that surface. If no default is declared, MakerVault explains what is missing and keeps **Slice** unavailable until you choose the fitted plate or select a profile that declares one. You can still save a draft. An undeclared default does not mean Textured PEI or Cool Plate. Cura and PrusaSlicer use their native profile settings rather than the named-plate picker.

## UltiMaker Cura

Cura runs behind MakerVault’s existing Workbench. It uses the same profile browser, setting categories, draft controls, **Slice** action and private G-code Library as the other engines. Settings are translated to native Cura options. Default values are taken from the selected Cura profiles, not from another slicer.

### Install and slice

1. On a Linux AMD64 slicer deployment, open **Engines** and install a verified, officially signed **UltiMaker Cura** version. Select the installed version. Use the same engine manager to update, switch back to an installed version or remove a version no queued or running job needs. Any signed-in user can manage engines by default; administrators can restrict engine changes in the administration panel under Slicer engine access settings.
2. In **Prepare**, select Cura and use **Search official profiles** to choose a compatible printer, filament and process. Cura's filament labels show diameter where the native profile supplies it. Match the diameter required by the printer, and leave the nozzle on **Profile default** unless you need a compatible alternative. Choose the actual printer model, not a similarly named one. Compatible options depend on the installed version and selected profiles.
3. Add your models, adjust the standard Workbench settings and select **Slice**. Review the thumbnail, estimates and toolpaths, then reopen the saved G-code from your private Library. Removing a runtime does not remove completed Library files. To re-slice a saved draft tied to a removed version, reinstall that version or explicitly select a compatible installed version and review its profiles.

MakerVault uses matching manufacturer bed artwork when available and its own correctly sized plate design otherwise. A marked no-print area comes from the selected profile and can still appear on the fallback bed.

### Supported tools and printer submission

Use shared controls for walls, infill, top and bottom patterns, brim and raft, normal and tree supports, and compatible support, seam and colour painting and modifiers. Multi-tool slicing and prime towers depend on the native printer profile and the requested combination. Cura’s plate-wide automatic adaptive layers are distinct from explicit per-object layer bands. Selective fuzzy-skin painting, regional wall-loop overrides and explicit per-object layer bands are unavailable; whole-object fuzzy skin remains a separate setting.

Cura produces G-code; MakerVault’s existing printer connection handles upload and start. A saved, eligible single-tool slice can be submitted through the normal confirmation flow when it matches the original printer and any explicit signed nozzle selection and passes the usual printer and file checks. Cura multi-tool files can be saved and reviewed but cannot be submitted through this flow without verified feeder mapping. A successful slice or simulated transfer is not physical printer validation.

## Anycubic Slicer Next (v1.7.7)

Anycubic Slicer Next is available in the same engine manager and **Prepare** workspace as the other native slicers. You may select compatible profiles for printers from different manufacturers; the slicer engine name does **not** dictate the brand of your owned printer. Full native functionality is conditional on the selected binary, printer profile and tested combination.

### Install and choose a version

1. Open the slicer engine manager, locate **Anycubic Slicer Next**, and inspect the available releases and their **source labels**.
2. Prefer the publisher's official Ubuntu DEB when verified and available. If the official distribution is unreachable, a separately identified and **pre-reviewed community AppImage** version may be offered.
3. Install an approved version and select it explicitly. Previously installed engine versions remain available; a different source or newly released version does not inherit old approvals. No arbitrary AppImage or unreviewed download may be added merely because it is newer.
4. Use native printer, process and filament profiles discovered from the installed engine. Compatible manufacturer artwork is shown on MakerVault’s standard 3D build plate. If no matching artwork is available, MakerVault shows its own plate design.

The independent community release reviewed for initial software acceptance was **MineTech13 Anycubic Slicer Next 2.0.0.7**. It is not represented as an official Anycubic-signed binary. A successful download, installation or startup alone does not qualify painting or advanced slicing; MakerVault checks native feature receipts for the exact installed executable and validates each job before preserving its G-code.

### Supported offline tools and limitations

- **Ordinary slicing:** independently qualified single- and multiple-material jobs using native G-code; native machine/process/material settings, model transforms and positions.
- **Painting and modifiers:** audited colour, seam, support and fuzzy-skin painting, variable-layer schedules, positive modifiers, negative cutters and **specific proven combinations**. Arbitrary mixed edits are not automatically approved just because the individual controls work.
- **Multiple logical materials:** software tests for independently assigned plain models extended to **16 logical tools** for the reviewed 2.0.0.7 executable. This does **not** establish physical ACE daisy chaining, slot routing or a 16-colour printer.
- **Prime tower and flushing:** supported tower placement and a separately qualified **bounded alternative purge-volume mode** for specific two-model/profile/volume conditions. The ordinary stock native route ignores some manual directional flushing overrides; unsupported values remain blocked.
- **Different per-model variable-layer schedules with prime tower enabled:** the reviewed binary rejects this combination (native exit 205). Match layer schedules or **explicitly** turn the prime tower off; MakerVault does not change it silently.

An unavailable effect should be treated as a **native compatibility limitation for the selected engine version and job**, not a reason to disable every painting tool or assume future upstream releases behave the same way. Do not bypass the compatibility message by swapping in an unverified binary or editing generated G-code.

**Physical Anycubic print submission, ACE material/slot routing and live print verification are not yet qualified** through the slicer adapter. Continue to prepare, slice and review G-code offline; do not infer hardware safety from a successful simulated plate. Physical validation is tracked in [issue #37](https://github.com/gavrd7/MakerVault/issues/37). See the [v1.7.7 release and upgrade guide](https://github.com/gavrd7/MakerVault/blob/main/docs/V1_7_7_RELEASE_GUIDE.md) for provenance, deployment and further acceptance details.

## Improvements included in v1.7.3

MakerVault **v1.7.3** includes merged [PRs #201, #202, #205, #206, #208, #214, #215 and #216](https://github.com/gavrd7/MakerVault/blob/main/docs/V1_7_3_RELEASE_GUIDE.md) plus the completed [PrusaSlicer integration PR #213](https://github.com/gavrd7/MakerVault/pull/213).

- **Fuller plates:** up to 200 instances are admitted under source-mesh, plate, memory and worker limits; varied models, independently positioned repeated sources and rotated-model clearance have improved. This is not unlimited bed capacity.
- **Creality single filament:** multi-model standard jobs use a validated, placed STL path without changing CFS/paint/modifier handling.
- **Large G-code review:** complete-source streamed layer indexing and lossless batches, with **Retry remaining layers** after mobile transport failures, avoid dropping full-detail toolpaths. Heavy prints still require time and memory.
- **Local model size:** Add models supports STL files and compressed 3MF archives up to 128 MiB each. Available server memory and geometry complexity still determine what can be prepared and sliced. The plain STL geometry ceiling is five million triangles when memory permits; dense binary STLs can hit the file-size cap sooner. For 3MF geometry imports, only geometry and its linked assets are expanded, with separate limits on the expanded data.
- **Correct thumbnails and material display:** geometry-based isometric previews depict genuine cavities and cuts and signed surface paint, defaulting to actual assigned physical slot colour, then linked spool, then saved/native swatches. An explicit colour override changes **only** preview metadata, never the selected nozzle/material tool.
- **Native engine management:** installer uses reviewed runtime identity and active installed version to resolve matching official profiles. Preserved engine storage and the four-container deployment are unchanged.

For practical upgrade and troubleshooting steps, read the [v1.7.3 release notes](https://github.com/gavrd7/MakerVault/blob/main/docs/V1_7_3_RELEASE_GUIDE.md).

## 1. Enable the slicer service

The single `docker-compose.yml` starts MakerVault, PostgreSQL, Redis and the separate combined slicer container named `makervault-slicer` (Compose service `makervault-slicer`, with the legacy network alias `slicer-worker` retained for compatibility) for **four long-running containers**.

**Existing installations do not need to rename their Compose service.** `slicer-worker` remains a valid user-chosen service key, and the previously published Compose file continues to work. The name `makervault-slicer` is simply the new default in the repository's example file. User-managed service keys may differ as long as the internal worker/installer URLs resolve to the service's name or Docker-network alias. The new example supplies the legacy `slicer-worker` DNS alias as well.

**If all engines disappear after editing a custom Compose file:** verify both `MAKERVAULT_SLICER_WORKER_URL` and `MAKERVAULT_SLICER_INSTALLER_URL` in the main container. For a service named `makervault-slicer`, use `http://makervault-slicer:8088` and `http://makervault-slicer:8091` respectively, or retain the old hostname as a network alias on the shared network. A healthy slicer container does not prove that these application URLs resolve. Back up the Compose file, correct both URLs, validate with `docker compose config --quiet`, then run `docker compose up -d --force-recreate --no-deps makervault`. Do not uninstall engines or delete the engine store to repair DNS. Verify installed engines reappear and submit a small test slice.

```bash
docker compose exec makervault python3 -c 'import urllib.request; print(urllib.request.urlopen("http://makervault-slicer:8088/health", timeout=30).read().decode())'
```

Use the actual worker hostname in custom deployments. A healthy response lists the verified installed engines.

**Only if you voluntarily replace your existing Compose file with the renamed example:** Docker Compose considers the new service key a different service, even though `container_name: makervault-slicer` is unchanged. Finish active slicing jobs first, then remove the old container by name (`docker rm -f makervault-slicer`) and run `docker compose up -d --remove-orphans` from your deployment directory. This is a one-time container recreation, **not** a data/volume migration; never use `down -v`. Run `docker compose logs <your-service-key>` using whichever name your Compose file defines.

The combined slicer container has two isolated processes with different credentials and filesystem permissions:

- The **worker** runs verified slicer binaries and cannot write to the engine store or make outbound connections.
- The **installer** installs or switches an individual approved engine version into persistent storage when explicitly requested by an administrator.

The published image prepares standard root-owned bind mounts and named volumes at startup and retains compliant installer-owned stores. The application does not require a Docker socket, and Redis, PostgreSQL and the slicer publish no host ports. All services share the one `makervault` Docker network.

Before enabling the slicer container:

1. Preserve your existing `.env`, database, media, encryption keys, backups and engine-store volumes. For a first installation, use [the environment guide](../getting-started/environment.md).
2. Configure distinct worker and installer tokens, a **reviewed combined worker image pinned to its immutable digest**, and the native engine identity/checksum values. Only use actual release-approved values.
3. Validate `docker-compose.yml`, including all required environment settings.
4. Start the slicer container alongside the base services; check that the worker and installer endpoints are healthy before installing an engine.

```bash
sudo docker compose config --quiet
sudo docker compose up -d
sudo docker compose ps
```

**Important:** The release workflow publishes the separate combined GHCR slicer image before the main image, and bakes the reviewed slicer digest into the main application image. The slicer still requires verified native engine identities; it cannot be deployed securely with placeholder tokens or example checksums. The old standalone staging and production Compose overlays have been retired; existing staging operators must review their private settings and volumes before switching to this one-file deployment. Use the release-matched combined slicer image (for example, `makervault-slicer:1.9.7`); the older `0.1.0` image is incompatible. No manual slicer-image publishing or digest copy/paste is needed for normal installations. Do not substitute the older image or build one locally as part of routine installation.

### Choose where slicer engines are stored

The single `docker-compose.yml` uses the `SLICER_ENGINE_STORAGE` variable. The default is the persistent Docker volume `makervault_slicer_engines`; an absolute host path such as `/srv/makervault/slicer-engines` is also supported. The slicer container always sees this storage at `/opt/engine-store`.

The published image supports installer-owned stores with no group/world write access, and root-owned stores with write access restricted to installer GID `10002`. A standard root-owned host folder is prepared automatically. Unsafe or incompatible filesystems fail closed with a diagnostic. **Changing the setting does not migrate an existing engine installation.** Back up and copy installed engine data before switching storage, then verify the engine registry and permissions. See [the storage guide](../getting-started/storage.md#slicer-engine-store-permissions-important-for-custom-mounts).

### Elegoo Slicer / CANVAS native integration

This section documents the native software integration merged in [PR #220](https://github.com/gavrd7/MakerVault/pull/220) for v1.7.4. Physical CANVAS hardware validation is still outstanding. Elegoo Slicer runs through the shared MakerVault slicer worker and native JSON profile hierarchy; MakerVault does **not** rebuild the upstream slicer. On the official **1.5.3.5** Centauri Carbon 2 / CANVAS CLI, a two-filament 3MF originally caused native SIGSEGV. MakerVault's job-local adapter now supplies native material indices, per-filament diameters, extruder variants and colour vectors before loading the ordered original filament profiles. The same adapter is used by the production execution route and native acceptance fixture.

Multi-material jobs select the native printer/process profiles, explicit material-slot-to-tool bindings and matching native filament profiles. A correct toolchange or visible purge tower alone is insufficient: MakerVault also audits actual positive-extrusion paths inside each assigned source model, failing the slice if a tool is missing or prints in the wrong model. Paint masks are exported using the existing fingerprinted V2 facet exporter. The official native 1.5.3.5 acceptance suite now verifies support, seam and fuzzy masks, partial/mixed seam blockers, plus the qualified colour+support, colour+seam, colour+fuzzy, support+fuzzy and seam+fuzzy pairs. Support + seam and support + seam + fuzzy combinations are also native-qualified on one upright model with independent source-local audits. Two separately seam-painted models, two separately fuzzy-painted models, one support-painted plus one seam-painted model, and a three-model seam/support/fuzzy plate can be sliced under signed, model-count-limited, single-material worker contracts. Painted seams can also coexist with a verified cylinder or sphere positive modifier or a cylinder or cone negative cut, provided every post-slice region and seam audit passes. A single original source supports native-qualified 45°/90°/180° rotated support painting or uniformly scaled 80%/120%/150% fuzzy painting under exact transform admission and post-slice source audits. Painted seam with a positive 20 mm or 24 mm cone modifier (50% regional infill) and with a 6 mm negative sphere (8 mm height at the qualified placement) are also conditionally admitted: every generated G-code must pass the original shape and seam audits. Other rotations, scales, cone sizes and larger negative spheres remain unqualified. Support, seam and fuzzy **individually combined with variable layer-height bands** also passed the production source-local paint and positive-E layer audits and are admitted on one upright single-material model. **Two-tool CANVAS colour + variable layers is also verified** on one original painted source, using both independent colour-deposition and deposited-height audits. Four-tool CANVAS colour with variable layers requires disabling Prime tower in Process settings: native acceptance demonstrated all four painted tools and both requested height bands with the tower disabled. The tower-enabled combination exits code 154 upstream. The production worker checks the effective setting and retains both audits. Official native 1.5.3.5 A/B acceptance also supports one support, seam or fuzzy mask together with exactly one validated per-object sparse infill density or wall-loop setting (not both simultaneously). Seam painting with one positive independent box-shaped infill modifier passed separate source-local and regional audits and is admitted under an explicit signed single-material worker contract. **Seam painting with a single negative box is conditional**: the 8 mm
interior cut passed 88/89 native seam starts, but the 16 mm cut failed
(49/89). MakerVault admits the signed single-source native attempt only
when strict structural checks pass; both negative-region and original
source-local seam audits must pass before G-code is retained, as do unqualified multi-model/multi-material combinations and physical CANVAS operation; an offline CLI pass never certifies hardware.

For the exact qualified shapes, independent native auditors must still pass on every generated job; a saved draft retains richer masks even if a selected engine/version cannot slice them. Detailed developer qualification boundaries are in the developer document `docs/development/ELEGOO_SLICER_ENGINE.md`. The bundled upstream **Creality K2 0.4-mm** machine preset currently declares a cut-retraction value beyond the official 1.5.3.5 CLI range, so that specific incompatible preset is unavailable in Elegoo rather than silently modified. Other K2 profiles must qualify independently.

**Version handling:** 1.5.3.5 identifies the native acceptance version, *not* a hardcoded installation constraint. Administrators can install, switch, update, roll back and remove published approved Elegoo releases through the same engine manager; another installed version cannot automatically inherit 1.5.3.5's native feature qualification.

**Plain CANVAS plates:** With the native Centauri Carbon 2 0.4 mm profile and Elegoo Slicer 1.5.3.5, MakerVault can slice two plain parts assigned to two slots, or four plain parts assigned to three or four slots. For a four-part, three-slot project, assign the two same-colour parts to the same slot and select a matching Elegoo filament profile for each used slot. This path uses the native tower and flushing defaults and verifies each part’s material in the generated G-code.

**Native CANVAS flushing:** On the official CC2 1.5.3.5 CLI, user-selected directional flushing volumes and the nozzle multiplier change the emitted `M6211 T<n> L<length>` requests, even when positive extrusion inside the purge tower remains unchanged. The `L` field is the firmware-requested filament length, approximately `volume_mm³ × multiplier ÷ (π × (filament_diameter_mm / 2)²)`. MakerVault now checks explicit directional requests against these native commands using the imported filament diameter and validated slot→tool bindings. This confirms **native G-code command generation, not physical printer purge volume, colour purity or actual feeder movement**. Keep the printer firmware's original change macros; do not insert new M-codes into a slicer job.

**Printing:** A finished Elegoo G-code file uses the same explicit upload/start confirmation and live-connection checks as other MakerVault jobs. Offline slicing cannot verify which physical CANVAS feeder slot is loaded, the M6211 toolchange macro on printer firmware, real purge quality or printer start acknowledgement. Physical qualification remains tracked in [hardware-validation issue #37](https://github.com/gavrd7/MakerVault/issues/37). Do not infer hardware compatibility from an engine recommendation label.

## 2. Install an engine

Open **MakerVault Slicer** and select **View engine installations** (or its equivalent engine-management action). Administrators can review installed and available versions, choose an engine and request an explicit **Install**, **Update**, **Switch** to an approved installed version, or **Uninstall**.

| Engine | Native integration |
| --- | --- |
| **OrcaSlicer** | Engine Manager offers the official [2.5.5 AppImage](https://github.com/OrcaSlicer/OrcaSlicer/releases/tag/v2.5.5) with upstream K2 cut-retraction and Arachne fixes, matching native profiles, and no automatic replacement of the active version. Reviewed 2.5.0, 2.5.3 and [2.5.4](https://github.com/gavrd7/MakerVault/releases/tag/orcaslicer-2.5.4-mv1) remain available as before. |
| **Creality Print** | Native slicing, Creality profiles and supported multi-material/painting; mapped CFS submission for eligible stock K2/K2 Plus output; other expanded layouts may be preview-only |
| **Bambu Studio** | Integrated native slicing, native profile catalogues, multi-colour assignments and validated painting functions |
| **PrusaSlicer** | Stable 2.x: official GPG-verified Flathub/OSTree Linux application and GNOME runtime; optional 3.0 beta: reviewed relocatable source build with publisher-direct runtime. Existing installed versions remain supported. The prior 2.9.7 MMU/XL/INDX native test evidence, restrictions and material/tool audits are still version-specific. |
| **Snapmaker Orca** | U1-oriented native slicing, shared profile management, paint/modifier and combined-feature software acceptance with engine/version-specific guards; U1 physical printing and toolchange behaviour remain unverified. |
| **Elegoo Slicer** | Native profiles and version management with Centauri Carbon 2/CANVAS software-validated 1.5.3.5 paths and conditional painting, flushing, towers and modifiers. Physical CANVAS validation remains outstanding. |

Availability depends on the exact approved engine binary and version being installed and verified on your host. For example, the Bambu Studio integration has native-binary regression coverage for version **02.09.01.70**. Do not treat future versions or every manufacturer preset as automatically compatible.

Engines and their saved printer/process/filament profiles are separate. Uninstalling one engine must not delete another engine, models or previously saved G-code. Reverting to an older version requires an approved digest; it is not a silent download of an unrelated upstream binary.

If the interface says the slicer service is unavailable, first check that the combined container is healthy and that the worker/installer credentials and approved engine identities agree. An engine shown in a catalogue is not necessarily installed.

## 3. Select your printer and native profiles

Choose the slicing engine, then choose a printer and its matching **native printer, process and filament profiles**. Use **Change printer/profile** to search or import official profiles; the profile search and build-plate selection are available within the common slicer workflow.

- Pick profiles for the **same engine/version**, preserving native inheritance and material requirements. Presets are not interchangeable between Orca, Creality, Bambu and Prusa simply because they share a printer model name.
- Choose a compatible build plate, nozzle size and printer volume. Bed dimensions or catalogue availability do not prove firmware-level print compatibility.
- Select the filament profiles for every material you intend to use. The associated MakerVault spool can suggest a material and display colour, but selecting a spool does not physically load it or automatically consume its stock.
- Use saved or custom process settings where supported; inspect the resulting G-code when moving between printer or firmware profiles.

A network connection to the printer is **not** required merely to slice and save G-code.

## 4. Prepare a build plate

Add STL/3MF files from the Model Library or by uploading them. In the shared preparation workspace, inspect their arrangement and available scale, rotate, move and per-object settings. Use the object tree to select the model or part you want to edit.

**Printability advisories.** The plate editor highlights steep downward-facing geometry when requested and warns about raised models. If possible support needs are detected and automatic supports are disabled or unknown, you can review the settings or explicitly continue slicing. This is a conservative estimate, not a support generator; bridges, manual supports, assemblies and modifiers may be printable. There is no automatic change to support settings. The active plate is checked in Prepare and Quick slice; other plates are checked after slicing. For smaller, complete G-code outputs, MakerVault also checks for possible disconnected deposition regions and reports their layer heights. If detected, review those layers before confirming printer submission. Complex, sampled, ambiguous or oversized output may not be checked, and absence of a warning never certifies printability.

Use **Open project (.3mf)** to bring in a saved MakerVault project or a compatible project exported by another slicer. Review the detected plate, placement, separate parts, colours and compatible settings before replacing unsaved work. Parts imported as one assembly remain separately editable; their shared assembly is not treated as an overlap just because their bounding boxes touch or intersect.

Use **Imported 3MF settings** to find compatible printer, process or filament profiles in the selected engine's official catalogue. Apply supported print settings and explicitly map source filaments to your chosen materials. Imported display colours do not select physical bays. Unsupported vendor settings, paint or modifiers may not carry over; review the import summary before slicing. Use **Add models** if you only want the geometry on your current plate.

Use **New project / Reset slicer** for an empty plate without reselecting the engine, printer, nozzle, build plate type or native profiles. This discards unsaved models and plate edits, not saved drafts or library files. To switch engines, use the engine selector on **Slicer setup**.

Depending on the engine, native process profiles and nozzle topology, the available controls include:

- Global and per-object print settings, supports, seams and fuzzy skin.
- Material/colour assignment and compatible painting tools.
- Support enforcer/blocker painting, seam painting and fuzzy-skin regions.
- Variable-layer-height editing.
- Multi-material flush-volume and prime-tower settings.

These tools are not universal guarantees. A one-nozzle filament changer has different constraints from a true multi-extruder printer; missing profile data or native binary limitations can cause a request to be rejected. MakerVault checks selected native output where feasible rather than silently claiming unsupported paint or variable-height settings worked.

For Bambu Studio, real binary tests verified two-material output for distinct objects and a facet-painted model, real support-enforcer extrusion on an overhang, seam/fuzzy effects, directional flush-multiplier changes and prime-tower X placement. Variable-layer verification covered requested **0.10 mm / 0.15 mm** bands; an unsupported **0.30 mm** request was rejected after the native binary failed to honour it. This is validation of defined fixtures, **not a guarantee of successful real-world printing**.

## 5. Slice, review and save G-code

Choose **Slice** at the top next to the profile controls or at the bottom of the Workbench to produce G-code. Supported infill and layer patterns have preview icons beside their names. Wait for the result and inspect the preview, output and available print metadata. The G-code viewer displays supported estimated duration, filament usage and nozzle/bed temperature information extracted from executable commands or labelled profile comments where appropriate.

While a slice is active, the Workbench and saved slice views show its current stage: **queued**, **preparing**, **generating G-code**, or **checking and saving**. Once the slice starts, the display includes elapsed time. Fast stages can pass between refreshes.

With a compatible MakerVault slicer worker and a supported release of OrcaSlicer, Bambu Studio, Elegoo Slicer or Snapmaker Orca, MakerVault shows the engine's own percentage while it generates G-code, when the engine reports it. This is engine progress, not an estimate of time remaining. MakerVault still checks and saves the output before the job completes. Other engines or workers without this telemetry show the stage and elapsed time.

Check the printer identity, model position, materials/tools, layers, support paths, purge or prime-tower activity and start/end commands before sending anything to a printer. When metadata is absent, a preview cannot invent it; it also cannot fully simulate firmware behaviour.

You can save output to MakerVault's private **G-code Library**, review saved slice jobs and maintain your project/model assets. Slicing alone does **not** submit a job, start a printer, write the printer's material database or deduct physical filament.

In **Saved Slicer Jobs**, **Remove failed slices** includes older pages of results. **Clear removed G-code history** only clears the retained records of already removed output. Neither action deletes saved library files or project drafts.

## 6. Open the printer monitor and submit a print

The **Device** button opens the selected printer's existing live-monitor modal **over the slicer**. Closing it returns to the current slicer workspace without discarding your build-plate selections.

Printing is a separate, explicit workflow. Where a printer adapter and the selected G-code are compatible, choose a supported upload or print-start action, review the target printer and material/tool mapping, then confirm. The existing printer submission guards and telemetry checks still apply. Some adapters are monitoring-only, and proprietary multi-material commands may require additional physical validation.

On a native Creality connection, an HTTP upload response only means the printer responded. MakerVault checks that the filename and byte count are visible in storage before sending a print-start command. If the receipt says **Printer file not verified**, no start command was sent. Check the printer's own files rather than immediately sending it again. A sent start command is not confirmation that the printer began the job.

### Mapped Creality CFS printing

Use a newly sliced, eligible Creality Print job for a matching **K2 or K2 Plus** on a native Creality connection. Stock profiles with supported Creality Print builds can slice 3–16 assigned materials, subject to loaded bays and printer configuration. A three-colour K2 print was tested on hardware; higher counts and K2 Plus were checked in software, not on physical printers.

Before choosing **Review & start print**, confirm the printer is idle and review each proposed CFS bay and its loaded filament. MakerVault verifies the file and live mapping before sending a start command. Confirm the normal print review to authorise one start. No separate hardware-test checkbox or typed phrase is needed for eligible expanded slices on this build. Watch the printer for acceptance. If acceptance is unclear, check the printer and its receipt before sending again. The expanded mapped-print route applies to G-code up to **8 MiB**. Older results need a fresh qualifying slice; unsupported layouts remain ineligible.

See [printer controls](../integrations/printer-controls.md) and [printer compatibility](../integrations/printer-adapter-validation.md).

## 7. Update or remove engines safely

Use Engine Manager for individual engine lifecycle actions. Normal MakerVault application updates are **not** permission to replace every native slicer binary.

For application updates, retain the persistent engine volume. Read [Update MakerVault](../administration/updates.md). Never use `docker compose down -v`: it can remove database, media, encryption key and installed engine storage.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| **MakerVault Slicer unavailable** | Worker health, service DNS, separate credentials and published image identity |
| **No engines shown as installed** | Installer health, persistent engine-store permissions and approved engine versions |
| **Profiles cannot be selected** | Native profile type, required parent profiles, engine/version and printer/nozzle compatibility |
| **Slice rejected** | Real native capability, model/3MF integrity, assigned material/tool count and process settings |
| **Unexpected colours or purge** | Tool mapping, flush volumes, tower placement, G-code preview and printer firmware requirements |
| **Device monitor closes to another page** | Refresh to a version including the in-place Device modal fix; the monitor should no longer navigate away |

For a release install or upgrade, record the exact engine/version and non-sensitive diagnostic logs. Do not share secrets or unredacted full `.env` files.

## Further guidance

- [Getting started and Docker installation](../getting-started/install.md)
- [Environment configuration](../getting-started/environment.md)
- [Models and revisions](../using/models.md)
- [Printers, filament and spools](../using/printing.md)
- [Upgrade and backup](../administration/updates.md)
