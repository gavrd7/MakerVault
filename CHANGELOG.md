# Changelog

## v1.9.7 — Spoolman sync respects archived and deleted spools

- **Archived spools stay out of MakerVault imports.** Only active Spoolman spools are pulled into inventory, including in import-only mode.
- **Deleted spools stay deleted.** When you delete a Spoolman-linked spool in MakerVault, later syncs no longer add it back. Two-way sync does not unarchive spools in Spoolman or write to missing remote records.
- **Existing inventory stays intact.** The upgrade does not automatically delete spools brought in by earlier syncs. Review any old entries separately.

**Upgrading:** Update the app and slicer worker together and keep your existing engine store. If you paused Spoolman sync, run one manual sync first. See the [upgrade instructions](docs/guide/administration/updates.md#after-upgrading-to-v197).

## v1.9.6 — Faster everyday views and more reliable maintenance

- **Less waiting in everyday views.** The dashboard, storage summary, printing overview and model library do less repeated work. Opening a printed part from a link no longer loads the same details twice.
- **A cleaner Engine Manager.** Installed versions no longer appear again in the available downloads list. Other versions are still shown.
- **More resilient filament catalogue refreshes.** A manufacturer source that cannot be resolved is recorded and skipped without stopping the refresh.
- **Legacy backup compatibility.** The optional host backup helper recognises the standard Docker Compose filenames, including the `docker-compose.yml` supplied with MakerVault. The managed Backup & Restore flow is unchanged.

**Upgrading:** Update the app and slicer worker as a matching pair and keep your existing engine store. See the [upgrade instructions](docs/guide/administration/updates.md#after-upgrading-to-v196).

## v1.9.5 — Faster engine management and slicing

- **Engine Manager opens faster.** See installed versions and install or uninstall progress without waiting for upstream release checks. A slow or failed refresh no longer hides the last known installed list.
- **Less work before and after slicing.** Large model transfers use less app memory, Cura inventory avoids duplicate checks, and fallback thumbnails render faster without changing the G-code commands.
- **Clearer Cura profile choices.** Official filament results distinguish sizes such as 1.75 mm and 2.85 mm, and incompatible filament diameters get a specific error instead of a generic slice failure.

**Upgrading:** Update the MakerVault app and slicer worker together and keep your existing engine store. See the [upgrade instructions](docs/guide/administration/updates.md#after-upgrading-to-v195).

## v1.9.4 — Slicer engine installation hotfix

- Restore signed UltiMaker Cura installs on the combined slicer worker.
- Fix official release matching for PrusaSlicer and for Creality Print, Bambu Studio, Snapmaker Orca and ElegooSlicer versions that need an upstream profile lookup. Existing installed engines are left in place.
- Let signed-in users install and uninstall Cura under the same policy as the other engines. Administrators can still restrict engine changes; the restriction is off by default.
- Update the application and slicer worker together. See the [upgrade instructions](docs/guide/administration/updates.md#after-upgrading-to-v194).

## v1.9.3 — Import slicer projects and print in more colours

- Open a compatible external 3MF project with supported placements, separate editable parts, colours and print settings. Review missing information and map the imported materials before slicing. **Add models** remains the geometry-only option.
- Slice stock Creality K2 and K2 Plus plates with up to 16 assigned materials on reviewed Creality Print builds. Eligible new jobs use the normal print review with verified CFS bay mapping, without an extra test checkbox or typed phrase. A physical three-colour K2 print passed; the wider 3–16 range was validated in software.
- Download the reviewed OrcaSlicer 2.5.4 compatibility build in Engine Manager. It supports the stock K2 30 mm cut-retraction setting, and installing it does not replace your active engine.
- Use the top **Slice** action, see icons for supported infill and layer patterns, and clean up failed slices or retained records of removed G-code separately.
- Update the application and slicer worker together. See the [slicer guide](docs/guide/3d-printing/slicer.md) and [upgrade instructions](docs/guide/administration/updates.md).

## v1.9.2 — Faster, clearer slicing

- Speed up slicer startup and model loading, and keep the selected engine, printer and profiles when starting a new plate.
- Show slicing stages and elapsed time for every engine, with native percentages where supported.
- Reduce overhead when returning finished slices and verify K1 uploads before requesting a print start.

## v1.9.1 — Make MakerVault yours

- Choose from seven colour palettes and independently select Light, Dark or Follow device. Preview changes before saving them to your account.
- Desktop navigation has new icons. The compact mobile navigation keeps its text labels without icons.
- Improved colour consistency across dashboards, printer cards, project workspaces, dialogs and the slicer. Recent print names and details wrap on phones, and model actions no longer crowd each other.
- The slicer uses the printer profile’s declared build plate in engines with named surfaces. Choose the fitted plate if the profile has no default. Cura and PrusaSlicer keep their native settings.
- See [appearance settings](docs/guide/using/appearance.md) and [upgrade guidance](docs/guide/administration/updates.md).

## v1.9.0 — Workshop notifications and email settings

- Choose which printer, inventory, project, device and account events you want to hear about. All alerts start off.
- Check the header bell or send alerts by email, Gotify, Apprise API, ntfy, Home Assistant or browser push. Test each destination and set quiet hours for external delivery.
- Receive printer alerts as soon as MakerVault detects a pause, fault or reported filament runout. The worker checks again every minute for missed deliveries.
- Configure SMTP for password resets and notification email in Settings or `.env`. Saved settings take precedence.
- [Back up before upgrading](docs/guide/administration/updates.md). See [SMTP setup](docs/guide/advanced/email.md) and [workshop notifications](docs/guide/using/notifications.md).

## v1.8.5 — Project planning and workshop inventory

- Clone projects with optional attachment copies, or save reusable project and BOM templates. New projects start in Planning without copied stock allocations.
- Review alternatives from available inventory when a board or component is missing. MakerVault explains catalogue matches and gaps, asks you to confirm, and preserves the original BOM requirement in history.
- Track incoming purchases separately from available stock. Receive partial deliveries, cancel outstanding quantities and record returns, with optional private invoices and courier tracking details.
- Back up before upgrading. See [Projects and BOMs](docs/guide/using/projects.md), [Inventory and incoming stock](docs/guide/using/inventory.md) and the [upgrade guide](docs/guide/administration/updates.md).

## v1.8.1 — UltiMaker Cura in MakerVault Slicer

- Install and manage official signed Cura runtimes on Linux AMD64 through the shared engine manager. Discover compatible printer, nozzle, filament and process profiles in the Workbench.
- Slice through the normal MakerVault workflow using shared settings, including supported tree and normal supports, painting and modifiers. Reopen native G-code in your private Library with print estimates, layer preview and a thumbnail.
- Use MakerVault’s existing confirmed printer submission for eligible single-tool Cura jobs that match the original printer and any explicit signed nozzle choice. Multi-tool G-code remains available in the Library; feeder mapping is not verified for submission.
- Update the application and slicer worker together. See the [Cura guide](docs/guide/3d-printing/slicer.md#ultimaker-cura) for setup and native feature limits.

## v1.8.0 — Larger models and improved slicing reliability

- Improve large-model STL and 3MF import, geometry validation and slicer-worker transport, with clearer resource-limit feedback.
- Include the v1.7.9 placement and independent object-exclusion fixes described below.
- Update the application and slicer worker together; re-slice affected plates to benefit from the changes. Existing G-code is unchanged.

## v1.7.9 — Slicer placement and object exclusion hotfix

- Preserve each model’s Workbench position and rotation when slicing ordinary single-material plates across all seven released engines. Compatible printers can select and exclude models individually rather than seeing the plate as one object.
- Preserve separate object exclusion for supported jobs that assign different filaments to whole models, including Creality CFS, Elegoo CANVAS and Prusa MMU. Painted and modifier projects still use their existing slicing paths.
- Fix a Bambu Studio CLI crash when the first model uses the second logical filament. MakerVault rejects an affected slice if Bambu uses the wrong filament on a model wall; it does not disable the prime tower or modify tool-change commands. Smooth Timelapse in Bambu Studio is a verified software workaround for the tested X1C layouts, not a general engine fix.

Update the app and slicer worker together, then re-slice affected plates from the Workbench. Existing G-code is unchanged. See [PR #241](https://github.com/gavrd7/MakerVault/pull/241) and the [upgrade guide](docs/guide/administration/updates.md).

## v1.7.8 — Slicer filament and bed preview hotfix

- Preserve the selected filament colour in newly generated G-code metadata and print previews, including the Creality K2 case where black CR-ABS appeared orange. Thumbnail-only overrides do not change the filament used for print matching; existing G-code is not rewritten.
- Suggest a CFS bay only when the material and colour uniquely match a fresh reading from the printer. Uncertain matches stay unassigned for manual review, and two tools cannot be submitted to the same bay.
- Restore **Find official profiles** in the loaded-filament list and slot profile dialog across the seven integrated slicer engines. Search uses the selected engine and version.
- Use the same MakerVault 3D bed body beneath manufacturer artwork when switching slicers, without changing printable dimensions or the slicing origin.

See [PR #240](https://github.com/gavrd7/MakerVault/pull/240) and the [upgrade guide](docs/guide/administration/updates.md).

## v1.7.7 — Anycubic Slicer Next native integration

- Integrate **Anycubic Slicer Next** into MakerVault's existing multi-engine workbench for software-verified offline slicing, with native printer/process/filament profile discovery, version-aware engine management, compatible bed artwork and procedural plate fallback. ([#227](https://github.com/gavrd7/MakerVault/pull/227))
- Map verified native colour, seam, support and fuzzy painting, variable-layer schedules, positive/negative modifiers, selected compound edits, prime-tower settings and expanded logical material assignments onto shared MakerVault controls. Exact binary receipts, independently verified source-local G-code effects and qualified project shapes govern each capability rather than assumptions based on engine version.
- Offer the **official Anycubic Linux DEB first** and separately identify explicitly reviewed, SHA-256-pinned community AppImage alternatives when the publisher's distribution is unavailable. Validate archives, native executables, installed resources and profiles; preserve installed versions and explicit switching/rollback. Newly published or altered community assets require fresh review.
- Retain explicit native restrictions for unverified arbitrary combinations, stock manual flushing values that the native engine ignores, and different per-object layer schedules when a prime tower is enabled. A separate bounded alternative prime-tower purge route is admitted only under its exact native feature evidence.
- Preserve cross-engine regressions, native resource provenance and secure isolation. **Physical Anycubic printer submission, ACE feeder routing and real-world multi-colour validation are not claimed** and remain tracked in [issue #37](https://github.com/gavrd7/MakerVault/issues/37).

**Release preparation:** PR #227's reviewed community 2.0.0.7 native diagnostic passed offline feature, installer lifecycle and artwork acceptance, and the latest pre-version-bump workflows passed. The unchanged official publisher binary was not qualified because its download source was unavailable. Publishing v1.7.7, building its matching application/worker images, deployment checks and validation of the final version-bump commit remain separate release steps. See the [v1.7.7 release and upgrade guide](docs/V1_7_7_RELEASE_GUIDE.md).

## v1.7.6 — Resilient engine management and print submission

- Improve official release discovery with persistent verified catalogue caching, provider-specific recovery and GitHub rate-limit backoff. An optional GitHub token can be configured in Settings or the engine manager, or supplied through `MAKERVAULT_GITHUB_TOKEN`; anonymous operation remains supported.
- Improve AppImage extraction and native runtime checks, retain compatible historical releases, and preserve existing installed engines during catalogue outages.
- Repair official signed PrusaSlicer Flatpak installation, including isolated D-Bus setup, serialized discovery and installation, and private runtime cleanup on uninstall.
- Preserve baked worker image approval when a local Compose image tag overrides the runtime image reference.
- Enable shared native transport and feature eligibility across compatible installed engine versions, including OrcaSlicer 2.5.3 multi-model plates. Exact binary identity, native profile matching, geometry/material constraints and applicable G-code audits remain mandatory; historical feature verification is not automatically transferred to other releases.
- Hide internal parent presets from official profile search while retaining inheritance resolution, and prefill the selected printer model in filament searches.
- Fix printer submission from ordinary LAN HTTP origins using secure UUID generation and reliable error handling without weakening duplicate-dispatch protection.

Maintainer staging confirmed Prusa installation, Orca 2.5.3 multi-model slicing, parent-profile filtering, automatic filament model filtering and K1 HTTP print submission. PR [#230](https://github.com/gavrd7/MakerVault/pull/230) passed all 13 checks before release preparation. See the [v1.7.6 release and upgrade guide](docs/V1_7_6_RELEASE_GUIDE.md).

## v1.7.5 — Production stability hotfix

- Keep engine management responsive with asynchronous, coalesced release discovery, rate-limit backoff, cached verified releases and explicit outage reporting. Installed engine inventory remains independent of upstream availability.
- Distinguish unreachable workers from uninstalled engines; improve cold-start health probes, interrupted client handling and database startup recovery.
- Fix camera discovery rendering and ensure new plate objects inherit the selected spool colour.
- Clarify custom Compose service DNS aliases and non-destructive recovery guidance.
- Hotfix PR [#228](https://github.com/gavrd7/MakerVault/pull/228) passed all ten workflows, including 404 worker unit tests. Live deployment validation is separate.

See the [v1.7.5 release and upgrade guide](docs/V1_7_5_RELEASE_GUIDE.md).

## v1.7.4 — Snapmaker Orca, Elegoo Slicer, reviewed OrcaSlicer 2.5.3 and engine management

- Added **Snapmaker Orca** through the existing desktop/mobile slicer workbench, native profile/version management and U1-focused offline feature validation. Physical U1 printing, toolchanges and printer-start acknowledgement are not claimed. ([#218](https://github.com/gavrd7/MakerVault/pull/218))
- Integrated **Elegoo Slicer** and cross-manufacturer native catalogue workflows, including verified Centauri Carbon 2/CANVAS software-only multi-tool slicing paths and audited paint/flush combinations. Version 1.5.3.5 is a qualification target, not a hard installer lock; some complex combinations retain native guards, and physical CANVAS operation remains unverified. ([#220](https://github.com/gavrd7/MakerVault/pull/220))
- Released the **reviewed MakerVault OrcaSlicer 2.5.3 compatibility AppImage** alongside the existing 2.5.0 binary, with exact upstream profile version matching, retained rollback, secure SHA-256 verification, and real native K1/K2 G-code and modifier regression checks. The permanent engine binary is [published separately](https://github.com/gavrd7/MakerVault/releases/tag/orcaslicer-2.5.3-mv1). ([#224](https://github.com/gavrd7/MakerVault/pull/224), [#222](https://github.com/gavrd7/MakerVault/pull/222))
- Fixed the consolidated installer endpoint after the Compose service rename and automatically refresh active slicer versions, capabilities and saved profiles on install/update/switch/removal. Faster official catalogue opening, real-catalogue known-printer model preselection, and **Generic** cross-vendor filament searching apply across engines without fabricating source manufacturers. ([#219](https://github.com/gavrd7/MakerVault/pull/219), [#222](https://github.com/gavrd7/MakerVault/pull/222); superseded [#225](https://github.com/gavrd7/MakerVault/pull/225) was incorporated into #222)
- Updated **PrusaSlicer distribution** to use the publisher's GPG-verified Flathub/OSTree application and matching GNOME runtime rather than repackaging the native slicer. Existing installed releases remain intact; supported feature restrictions from the prior native tests still apply. ([#223](https://github.com/gavrd7/MakerVault/pull/223))
- Aligned the example Docker Compose slicer service name with `makervault-slicer`; the legacy `slicer-worker` DNS alias stays available and existing custom Compose service names do not require changes. ([#219](https://github.com/gavrd7/MakerVault/pull/219))

**Software validation:** The final PR #222 merge head passed 15/15 checks, and maintainer staging verified 8/8 targeted official-profile, version-switch and G-code tests, including a Creality K2 native slice. **Not claimed:** exhaustive advanced mixed-paint parity for every engine/version, physical Snapmaker U1/Elegoo CANVAS operation, or printer-specific toolchange/upload acknowledgement. See the [v1.7.4 release and upgrade guide](docs/V1_7_4_RELEASE_GUIDE.md) for supported boundaries and deployment steps.

## v1.7.3 — Native PrusaSlicer and shared slicer improvements

- Integrated **PrusaSlicer 2.9.7** as the fourth self-hosted native slicing engine through MakerVault's existing desktop/mobile workbench and installer. Includes official native printer/process/filament profiles, MMU and independent XL/INDX tool mappings, model-local multi-swatch painting, signed modifiers/negative volumes, and validated combinations of colour/support/seam/fuzzy painting. Verified native G-code is required; the upstream 2.9.7 MMU multi-material object-local variable-layer incompatibility remains rejected. Offline acceptance does **not** prove physical printer start or tool pickup. ([#213](https://github.com/gavrd7/MakerVault/pull/213))
- Includes the shared engine and preview fixes merged after v1.7.2. See [v1.7.3 slicer release and upgrade guidance](docs/V1_7_3_RELEASE_GUIDE.md) for the compatibility matrix, safe migration and exact capability boundaries.

- Improved admission for up to 200 positioned plate models under explicit geometry, archive and memory budgets; added rotated-model clearance checks and bounded, adaptive slicing preparation. This does **not** guarantee every full bed can be sliced. ([#202](https://github.com/gavrd7/MakerVault/pull/202), [#205](https://github.com/gavrd7/MakerVault/pull/205), [#208](https://github.com/gavrd7/MakerVault/pull/208))
- Fixed ordinary single-material Creality Print multi-model jobs using validated placed STL; painted, modifier and CFS jobs retain their native-specific routes. ([#206](https://github.com/gavrd7/MakerVault/pull/206))
- Extended large plain-text G-code inspection to complete streamed layer batches, with lossless transport and mobile **Retry remaining layers** rather than silently truncating G-code paths. ([#208](https://github.com/gavrd7/MakerVault/pull/208))
- Repaired combined slicer engine-store initialisation and added installed-version-matched, digest-verified Creality/Bambu runtime and official-profile management, preserving the four-container setup and retained engines. ([#214](https://github.com/gavrd7/MakerVault/pull/214))
- Added a safe geometry-only fallback when **Open project (.3mf)** receives a valid external slicer archive without MakerVault's own project manifest. Vendor settings, paints and multi-part editability are **not** reconstructed; MakerVault native project round-trips remain unchanged. ([#215](https://github.com/gavrd7/MakerVault/pull/215))
- Improved transparent anti-aliased, geometry-based thumbnails, including genuine cavities/negative cuts and face paint; uses physical filament slot colour ahead of linked spool and saved/native swatches. Explicit visual overrides affect previews only, not actual printing. ([#201](https://github.com/gavrd7/MakerVault/pull/201), [#216](https://github.com/gavrd7/MakerVault/pull/216))
- The premature PrusaSlicer merge [#199](https://github.com/gavrd7/MakerVault/pull/199) was reverted by [#212](https://github.com/gavrd7/MakerVault/pull/212). The complete native PrusaSlicer integration follows in **v1.7.3 via PR #213**; it was deliberately excluded from the v1.7.2 release. Other reconciliation PRs are integration-only.

## v1.6.0 — G-code Library, explicit printer submission and native Creality camera improvements

- Added a private, owner-scoped **G-code Library** integrated with Files, the Model Library and 3D Printing, including optional project/model-revision links and immutable file-version history.
- Added bounded plain-text G-code inspection with extracted machine/material hints, source preview and top-down XY path visualisation. Edits to complete supported text previews save as new versions; this is not a slicer or complete print simulation.
- Added **Start print / G-code** to compatible live printer connections. Choose a new upload, an existing MakerVault G-code or a file already stored on the printer. **Upload only** never starts printing; each start requires deliberate final confirmation.
- Added adapter-specific file browsing, transfer and explicit print submission for supported Creality LAN, Moonraker/Klipper and OctoPrint connections, with experimental firmware-dependent PrusaLink and FlashForge 5M-family routes. Bambu LAN provides certificate-pinned, read-only FTPS browsing; native Bambu upload/start is not enabled.
- Improved stock **Creality K1** file-list parsing and single-spool print-start with K1-specific file paths and WebSocket handling, independent of the K2 CFS protocol. The maintainer confirmed a **completed K1 print initiated from MakerVault native LAN on a clean stock firmware installation**. Modified K1 firmware had rebooted when printing from both MakerVault and the printer touchscreen; that printer-side incompatibility was resolved by a clean reinstall, not by installing additional printer services.
- Added native **K1 camera WebRTC** discovery/preset compatibility with MakerVault's existing authenticated same-origin HLS relay. K1 and K2 live camera previews were hardware-tested simultaneously; legacy K1 MJPEG and Helper Script presets remain available where installed.
- Added advisory G-code/printer compatibility checks, selected-printer identity and idle-state revalidation, persistent submission receipts and correlated printer-state confirmation. Uncertain print commands are **never automatically retried**.
- Implemented explicit **Creality K2 CFS** tool-to-loaded-slot review and proprietary mapped native print-start. **Native mapped-CFS start still needs controlled hardware validation**; do not imply universal Creality or third-party printer compatibility. No automatic spool deduction, printer material-database writes, binary BGCODE editing or integrated slicing engine.
- Updated release documentation, roadmap, printer storage routing and [public user guide](https://gavrd7.github.io/MakerVault-docs/using/gcode-and-print-submission/). Existing MakerVault Terminal v1.0.1 compatibility is unchanged.

## v1.5.1 — Connected terminal reliability and MakerTag maintenance

- Added Clean MakerTag to erase and verify writable, unprotected NTAG215 NFC user data while retaining the MakerTag registration and linked inventory item.
- Added Remove MakerTag with optional clean-before-remove; physical erasure must be verified before registration deletion, with durable recovery for partial completion.
- Consolidated browser-initiated terminal registration, NFC write, lookup and maintenance discovery into a single scoped `GET /api/device/v1/pending-work/` response every five seconds; independent heartbeat, permission and NFC write-authorisation checks remain.
- Improved native HTTPS keep-alive for repeated device polling, with `HTTPS_KEEPALIVE_SECONDS` defaulting to 15 seconds on the native HTTPS listener; external reverse proxies require their own keep-alive configuration.
- Compatible with **MakerVault Terminal firmware v1.0.1**, which uses native ESP-IDF HTTPS and corrected FreeRTOS worker memory cleanup. The maintainer reports all physical terminal validation tests passed, including stable idle heap during a two-hour-plus soak.
- Updated README, administration guidance and release compatibility notes. This maintenance release does not add new support for writing third-party filament RFID tags or making automatic changes to the printer material database.


## v1.5.0 — Full terminal interoperability

- Added read-only Creality printer material database snapshots with manual synchronisation and optional scheduled reads. Snapshot retrieval never writes to a printer or silently creates filament entries.
- Added scoped CFS material-code lookup for paired MakerVault Terminals, including colour and offline fallback support on the terminal.
- Added physical spool RFID identity capture using a paired terminal from the Spool Inventory UI.
- Added **one- or two-tag physical spool identity**, so separate RFID tags on opposite sides of the same reel resolve to one inventory record; retained UID uniqueness and explicit save.
- Improved Spoolman possible-duplicate review reliability.
- Compatible with MakerVault Terminal v1.0.0. Bambu Lab and Elegoo filament RFID readers are experimental, software-validated only and not verified using genuine tags.

## v1.4.6 — Terminal-first MakerTag creation

- Added paired MakerVault Terminal v0.8 support for starting MakerTag registration on the handheld without a browser, browsing server-sorted record categories with paginated results and an A–Z letter jump.
- Added scoped, owner-isolated device endpoints for record browsing and terminal-initiated registration, retaining HTTPS, `inventory:read`, `tags:write` and applicable account permissions.
- Supported explicit confirmation when replacing a recognisable foreign HTTP(S) NFC URL; Back preserves the original, and unsafe, malformed, locked, cancelled or expired operations fail closed.
- Preserved stable MakerTag identities across reassignment and recovery after incomplete NFC writes; generic RFID/MIFARE Classic remains UID-only.
- Creality CFS material decoding, payload writing and printer database synchronisation remain out of scope.


## v1.4.5 — MakerTags NFC writing and HTTPS resilience

- Added a single-confirmation MakerTags workflow for paired MakerVault Terminals: scan a compatible NTAG215, review reassignment when necessary, commit UID assignment, write a stable NFC Forum URL, read back the physical tag, and report verified completion.
- Added owner-scoped short links (`/t/MV-XXXXXXXX/`) that resolve the current assigned record without rewriting the physical tag after reassignment; URL generation retains the active HTTPS origin, including non-default ports, with optional override.
- Protected NFC writing through device permissions, exact UID and URL checks, lock/capability checks, short-lived server grants, explicit confirmation, cancellation and expiry handling. Generic RFID tags remain UID-only and their existing memory is not rewritten.
- Improved MakerTags naming, responsive filters, inventory/project/printed-parts entry points, and separated assigned-only status from NFC write verification.
- Improved native HTTPS availability with a configurable threaded Gunicorn listener (`HTTPS_WEB_CONCURRENCY`, default 2; `HTTPS_WEB_THREADS`, default 4) to prevent one stalled request blocking the entire listener.
- Requires compatible MakerVault Terminal firmware v0.7 with the experimental writer enabled in the supplied verified firmware build; older terminals retain read-only/UID assignment behaviour.


## v1.3.0 — Connected Devices and secure hardware pairing (release candidate)

- Added Connected Devices under Settings → User Account, with named hardware registrations, scoped permissions, firmware and heartbeat status, editable permissions, unpairing and deletion.
- Added an eight-digit, browser-approved pairing protocol for RFID/NFC terminals and future weighing stations. Codes expire after five minutes; a strong private device claim authorises one-time credential delivery after owner approval.
- Added automatically refreshing device status cards, with separate Wi-Fi, MakerVault API, hardware health and last-heartbeat information.
- Extended the v1.3 hardware device API with scoped, revocable keys, tag UID resolution/registration/assignment, owned record search, and weighing-station measurement and weight-history workflows.
- Enforced HTTPS for production bearer-authenticated device API endpoints; added insecure-request and trusted reverse-proxy regression coverage. Pairing endpoints also require HTTPS.
- Added migrations 0060–0063 and expanded backend/frontend tests; the final Connected Devices PR #146 passed GitHub backend, frontend and Docker checks, with physical RFID/NFC terminal pairing, heartbeat and TLS checks completed on staging.
- Published an illustrated Connected Devices user-guide chapter with phone Wi-Fi/server setup, trusted certificate setup, pairing, permissions, device status and troubleshooting.

**Scope notes:** The tested handheld firmware reads physical RFID/NFC tag UIDs, but on-device MakerVault record lookup, tag writing and Creality CFS payload decoding are not yet implemented. The weighing-station backend is an initial foundation and does not indicate calibrated hardware readiness. Handheld firmware source publication and version-label correction are tracked separately.

**Release gate:** Create the `v1.3.0` tag only after this documentation finalisation is merged and CI passes. Publish the matching GHCR image, validate its migrations and basic functionality on staging, then back up and upgrade production. Do not label the release published before those steps finish.


## v1.2.3 — Security maintenance (release preparation)

- Updated Django to 5.2.18 to address October 2026 security advisories.
- Updated the frontend build tool Vite to 8.3.3 for its patched security release.
- Raised Pillow to version 13 (`>=13.0.0,<14`) following the Python dependency audit finding for Pillow 12.3.0.
- Verified PR #141 GitHub Actions backend, frontend and Docker jobs passed; staging validation of the final published image, particularly HEIC conversion and image uploads, remains required.

**Release gate:** Merge this version-bump PR after CI passes, publish the v1.2.3 GHCR image through the existing release workflow, and verify the published image on staging before deploying to production.


## v1.2.2 — Release preparation

- Added direct Maker Tag shortcuts from inventory, projects, filament spools, reusable spools, printers, printed parts and printing/storage locations. Existing tags open directly; creation is prefilled with the target record.
- Added contextual return navigation from Maker Tag details to the originating record and 3D Printing subsection.
- Added permission-controlled deletion of QR, NFC and RFID Maker Tags, with confirmation and owner-scoped backend checks. Physical RFID/NFC media and separately recorded spool RFID UIDs are not erased.
- Added a dedicated Model Library navigation entry, preserving access from 3D Printing and fixing overview navigation between the two.
- Redesigned printing/storage locations with a compact overview, full-list modal, and Maker Tags, Edit and Delete actions in both views.

**Release gate:** Merge and validate #138, pass CI, then create the v1.2.2 tag and publish the matching GHCR image.


## v1.2.1 — Release preparation

- Expanded Maker Tags QR label printing with Compact (50 × 30 mm), Standard (70 × 50 mm), Large (100 × 70 mm), and custom label and QR dimensions.
- Added an adjustable single-label preview and independent checkboxes to include or omit the tag title, identity code and target type.
- Improved print-only CSS to exclude application dialogs and print one label without the surrounding interface.
- Added bulk selection, select-all-matching and batch printing of multiple active QR tags arranged across A4 sheets.
- Added target entity-type filtering to Maker Tags, including reusable spools and other supported targets; batch selection respects the active search and filters.
- Aligned checkboxes, QR markers, tag information and actions across desktop/mobile layouts.

**Testing:** Verify the frontend/backend CI checks, single-tag and batch printing on desktop and mobile, sheet pagination and scannability before publishing. The v1.2.0 feature set remains included.


## v1.2.0 — 11 October 2026

- Added reusable-spool hardware inventory, distinct from filament stock: physical reusable reels, owned/custom or 3D-printed designs, measured empty/tare weight, locations, condition, filament assignment/unassignment and assignment history.
- Added Maker Tag targeting and deep-link navigation for reusable spools, plus MakerVault-branded QR label centre icons and print previews.
- Standardised key **Add** actions across boards, components, inventory, projects, files, diagrams and other pages; fixed modal-close handling and related usability details.
- Expanded the reusable spool hardware catalogue with manufacturer and printable masterspool variants, source links, nominal empty weights and material/geometry/dryer data when available.
- Added reusable-spool catalogue detail views with image zoom, image coverage/maintenance diagnostics, and conservative automatic source-image matching.
- Added owner-specific image overrides: upload an image or securely cache a user-chosen public HTTPS image URL, with a reset to the shared catalogue image. Personal/printed spool designs support images too.
- Added **Suggest New Model** and **Suggest specification correction** with provenance and duplicate checks. Administrator submissions are approved immediately; other users' changes remain pending until a catalogue administrator reviews them in **Review Suggestions**.
- Approved/rejected items are removed from the pending review queue. Suggested values are not automatically deemed manufacturer-verified, and missing specifications stay unknown.
- Added migrations 0053–0058 and regression coverage for catalogue entries, images, permissions, source checks and suggestion review.

**Validation:** Reusable-spool and related regression tests, staging upgrade and migration consistency checks passed before release preparation. Automatic specification extraction and general online product search remain follow-up work.


## v1.1.0 — 2026 release

- Improved automated catalogue seeding, bounded batch continuation and restart-safe PostgreSQL checkpoints for boards, components, filaments and image records.
- Added safe manufacturer-backed technical enrichment for selected components and non-ESP boards, preserving existing user-entered information.
- Added lightweight generic component illustrations with distinct switch types, consistent board/component image display and safeguards against mismatched product imagery.
- Improved OrcaSlicer printer metadata recovery, including reuse of successful vendor manifests during partial-sync retries.
- Reduced repeated SpoolmanDB downloads during multi-batch filament enrichment by sharing an upstream snapshot.
- Added fair image-maintenance scheduling, image attempt diagnostics and protection against zero-progress requeue loops.
- Added starter-catalogue acceptance tests for repeatable seeding, coverage reporting and preservation of manual edits.
- Catalogue maintenance remains automatic by default. Some manufacturer data and exact product images may remain unavailable; no artificial completeness targets are implied.

**Historical note:** v1.1.0 focused on restart-safe catalogue enrichment and image maintenance; v1.2.0 subsequently expanded reusable spool management.


## v1.0.5 — 8 October 2026

- Added idempotent `scripts/generate_env_secrets.py` to generate only the Django and PostgreSQL secrets without overwriting custom `.env` settings.
- Integrated personal account and OIDC management views within the main Settings interface and renamed linked sign-in methods to Connected accounts; removed the unavailable Active sessions shortcut.

- Consolidated personal account and server-wide security links into permission-aware Settings sections; improved responsive layouts for existing Allauth pages.
- Added Admin, Supervisor, User and Viewer role assignment in user administration, with backend enforcement for operational settings and protections against self-demotion.

## v1.0.4 — 7 October 2026

- Added optional project priorities from P1 (highest) to P5 (lowest), with colour-coded indicators.
- Added optional project deadlines with approaching, due-soon, due-today and overdue states; completed/archived projects stop generating deadline urgency.
- Added project filtering and sorting by status, priority and deadline state, including an Attention ranking that combines deadline urgency with explicit priority.
- Added a Dashboard "Projects needing attention" panel for high-priority and deadline-driven work.
- Added one-click project completion, automatic Complete status when a completion date is set, a Clear filters action, and a confirmed Delete project control for permitted users.

## v1.0.3 — 5 October 2026

- Expanded the FDM/FFF printer catalogue with curated supplemental Creality models when OrcaSlicer lacks a profile-backed model entry.
- Kept OrcaSlicer as the preferred profile-backed technical source while allowing MakerVault to fill genuine model-presence gaps without overwriting curated/manual specifications.
- Kept catalogue presence separate from live-integration support and resin/HALOT printers explicitly out of scope.

## v1.0.2 — 4 October 2026

- Fixed printed-part creation so **Installed / in use** parts can be recorded without immediately assigning them to a project/installation; project assignment remains optional and can be added later.
- Improved printed-part form validation by surfacing backend field-specific errors beneath the relevant controls, visually highlighting invalid fields and clearing messages as fields are corrected.
- Added first-class Windows installation guidance for Docker Desktop, Docker Desktop with WSL2 integration, and Docker Engine running directly inside WSL2.
- Added Windows-specific guidance for storage paths, named volumes, networking, startup/lifecycle behaviour, backups and update commands.
- Updated the main README and installation guide cross-links so Linux and Windows users are directed to the correct deployment instructions.
- No database migration is required for this patch release.

## v1.0.1 — 4 October 2026

- Expanded filament catalogue enrichment beyond SpoolmanDB with verified supplemental manufacturer-backed entries, alias-aware matching and broader technical provenance.
- Added catalogue match, rematch and unmatch workflows for saved filament products, including reversible pre-match restoration for newer matches.
- Added spool-inventory catalogue status badges and clearer match-selection controls so users can distinguish filament colour from selection state.
- Improved Spoolman/CFS filament matching and colour visibility for similar records.
- Added model-aware decimal rounding for imported/enriched numeric values to prevent precision-validation failures.
- Improved manufacturer/TDS technical enrichment for density, nozzle/bed temperatures and drying guidance while preserving user-entered corrections.
- Routed Creality K2 camera video through MakerVault as authenticated same-origin HLS/fMP4; go2rtc remains loopback-only and Docker no longer needs to publish port 8555.
- Updated camera, reverse-proxy and troubleshooting guidance for the K2 same-origin path.

## v1.0.0 — released 3 October 2026

- Promoted the v1 release candidate to the first stable MakerVault release after completing the clean-install acceptance gate on a separate Debian/Docker host.
- Verified a fresh configuration, first-run migrations and catalogue setup, new superuser sign-in, inventory/project creation, encrypted private-file use, stack restart/persistence and a final successful `v1_release_preflight`.
- Verified native HTTPS on the fresh host using the MakerVault Local CA/server-certificate workflow on the separate HTTPS port.
- Confirmed the application and public user-guide repositories are green and the public documentation has been updated for the v1 HTTPS, storage and recovery workflows.
- Experimental printer adapters remain explicitly labelled experimental where representative hardware validation is still outstanding; issue #37 continues to track that post-release validation.

## v1.0.0-rc.1 — release candidate (3 October 2026)
- HTTPS certificate settings now guide Local CA setup as Generate → Download CA → Trust on this device → Open HTTPS, with expandable iPhone/iPad, Windows, macOS, Android and Linux trust instructions.
- TLS identity now follows `KEY_STORAGE` (`/app/keys/tls`) instead of creating a separate Docker volume, while managed backup v3 compatibility is retained.
- Add optional native HTTPS on a separate port inside the existing MakerVault container, with supplied PEM certificates or persistent MakerVault-generated self-signed certificates; reverse-proxy TLS over the standard HTTP port remains the recommended default.
- Extend managed recovery bundles to format v3 so MakerVault-owned TLS identity is preserved, while keeping older v2 bundles restorable; replacement-host recovery also adapts HTTP/HTTPS origins and refreshes managed self-signed certificates for the new host.

- Completed a representative off-server disaster-recovery rehearsal using a real managed `.mvbackup`; database, media, AES-256 private-storage key and deployment configuration restored successfully on a separate clean host.
- Added the v1 release preflight command and acceptance checklist, and passed private-storage authentication plus owner-isolation audits on the restored installation.
- Clarified account linking as additional sign-in methods for the same MakerVault account and prevent removal of the final usable sign-in method.
- Added shared modal keyboard focus trapping/restoration, visible focus treatment and reduced-motion support.
- Fixed duplicate account-page branding by keeping the fallback logo hidden while the real MakerVault logo loads.


- Reclassify implemented but unvalidated printer integrations as **Experimental** instead of **Planned**. Bambu/AMS, PrusaLink, Anycubic/ACE, FlashForge/material-station and compatible Elegoo/QIDI/Sovol/Snapmaker/Voron Moonraker profiles are selectable today; vendor-specific material systems not exposed by those adapters remain outside the claim.
- Add account onboarding visibility for local sign-up and SMTP-backed password recovery, including sign-up/reset links in the account shell and a superuser SMTP test action under Users & storage.
- Add a Firefox compatibility relay for Creality K2 WebRTC cameras using a pinned, restricted go2rtc process inside the existing MakerVault container; Chromium/WebKit keep the direct camera path and Docker remains a three-service deployment.
- Project cover/gallery uploads now accept JPEG/JPG variants (including MPO-style phone JPEGs), PNG, WebP, HEIF and HEIC; images are orientation-corrected and normalised to WebP for safe browser display.
- Improve camera source management: saved sources are disambiguated by feed type/endpoint, identical saves update instead of duplicating, and removal uses a dedicated source action.
- Add a superuser **Backup & restore** workspace for one-click managed backups, verification, download, deletion and recovery guidance, with automatic completion/failure feedback on the page and a global toast that survives navigation.
- Add managed backup creation inside the existing MakerVault worker with no Docker socket; web writes become briefly read-only and scheduled background mutations defer while database/media/key/configuration are captured into one `.mvbackup` bundle.
- Add guarded restore tooling with automatic pre-restore safety backups, plus verified off-server bundle recovery for replacement hosts.
- Persist managed backups independently through `BACKUP_STORAGE`; record bundle format/application version and revalidate checksums/archives before restore.
- Add backend/API/UI regression coverage and a three-container managed-backup recovery rehearsal using the normal MakerVault image.

- Provide a one-command backup helper with progress, a single protected recovery bundle, checksums and app restart on ordinary failures; exercise its output in the Docker restore rehearsal.
- Normalize application-code permissions in the Docker image so a checkout under `umask 077` cannot make commands unreadable by the app user; build CI under those restrictive permissions.

- Add read-only private-file authentication and recorded-checksum verification.
- Exercise synthetic PostgreSQL/media/key recovery on named volumes and bind mounts in Docker CI, including file revisions, owner isolation and missing/wrong-key failures.
- Expand backup transfer checks and distinguish automated recovery evidence from real-installation acceptance.


## v0.9.0.2 — Camera feeds (released 2 October 2026)

- Owner confirmed K1/K2 playback and accepted the compact automatic camera layout. Remaining hardware/route checks stay in issue #37.
- Reconciled README, roadmap and guide status with the current release and the v1.0 hardening plan.

- Dashboard and printer cards automatically show the last configured enabled camera, with a compact fullscreen control and no feed-selection/setup controls in the viewer.
- Preview selection persists on the server; camera setup is a separate printer action. Off-screen/hidden-page feeds pause, and per-tab media requests are queued to support multiple visible previews.

- Separated camera configuration from live telemetry; live-source creation now offers an optional camera step.
- Added on-demand camera previews to printer cards and dedicated dashboard camera links. Fixed retained navigation actions reopening a previous printer monitor.
- Owner confirmed successful K1 and K2 camera playback on 2 October 2026; specific routes/firmware and remaining lifecycle checks are still pending.

- Added shared camera-provider discovery/guidance across all adapters, K1 direct/Fluidd/Mainsail presets, experimental PrusaLink snapshots and recognised Anycubic/FlashForge HTTP sources. Unsupported native/cloud transports stay explicit.
- Added on-demand camera setup, discovery, source selection, stop/reconnect, orientation and fullscreen inside Open live.
- Added owner-scoped refreshed HTTP camera images and experimental Creality K2 legacy/token-protected WebRTC signalling. No automatic playback.
- Added same-host target validation, DNS pinning, strict TLS, redirect rejection, bounded image responses and camera credential redaction.
- Added protocol/access regression tests and browser playback lifecycle tests. Hardware playback validation remains pending.

## v0.8.0 — Printed parts

- Explicitly retain physical parts from successful prints, or record existing parts without a saved model or print link. No automatic creation.
- Track quantities, project installation, location, physical status, replacements and change history; reuse Maker Tags for printed parts.
- Keep filament analytics independent of saved models and retained parts. Whole-job usage/cost context is never duplicated into consumption totals.

## v0.7.3.2 — released

- Added bounded plain-G-code gram parsing, unambiguous owner-scoped live-job matching and a print-history G-code selector. Full-file weights count only for successful prints and are labelled estimated.
- Added Moonraker extrusion-length/metadata consumption estimates with explicit provenance, manual-usage precedence, no repeated-poll accumulation and no automatic spool deductions or invented waste/cost.

- Live-source setup now closes after saving and confirms the source/printer on the overview. Save failures retain setup values and display the reason in the dialog.

- Print Analytics and recent prints distinguish missing material usage from recorded zero, show usage coverage for partial totals, and preserve small fractional gram values.

- Equalised loaded-filament card heights across rows and stabilised model-library title, badge and action placement at narrow panel widths.

- Fixed narrow printer headers and live-source modal overflow; single printer cards now fill the available width and loaded filament slots use responsive columns.
- Added compact, accessible Pause, Resume and confirmed Cancel icons beside progress summaries on the dashboard and 3D Printing page, using the same opt-in and job validation as the live monitor.
- Dashboard Open live opens the selected printer directly. Camera metadata now explicitly says when a viewable feed is unavailable.

- Added disabled-by-default per-source Pause, Resume and confirmed Cancel for Creality local, Moonraker manufacturer profiles and OctoPrint.
- Added ownership/editor permission checks, fresh job/state validation, persistent command receipts, replay protection and a short cross-source command cooldown.
- Added explicit sent/uncertain-delivery messaging without fabricating printer state or Print History results.
- Added optional-control documentation and regression coverage for permissions, CSRF, opt-in, changed jobs, request replay, uncertain delivery and exact protocol commands.
- Other adapters remain monitoring-only in this control pass. K2 and other hardware control validation remains outstanding.

## v0.7.3 — in development

- Started the live printer connectivity milestone with a provider-neutral `PrinterConnection` layer that attaches multiple live sources to one physical MakerVault printer without duplicating inventory.
- Added first-class local Moonraker/Klipper and OctoPrint adapters with a shared normalised snapshot contract for online/state, current job, progress, elapsed/remaining time and tool/bed temperatures.
- Added owner-scoped live-connection CRUD/refresh APIs, redacted API-key handling, configurable 10–3600 second polling metadata and explicit adapter capability reporting.
- Added a printer Live monitoring workspace in the 3D Printing UI with source setup, connection testing/refresh, status/temperature/job display and read-only-first capability messaging.
- Added explicit experimental placeholders for Creality local, Bambu Lab, Anycubic, FlashForge, Prusa, Elegoo, QIDI, Sovol, Snapmaker and Voron/community adapter families so unvalidated hardware support is not presented as complete.
- Implemented the first experimental Creality LAN telemetry adapter over the same local port-9999 WebSocket used by Creality Print/CFS: printer state, filename, progress, elapsed/remaining time, layer counts, nozzle/bed/chamber temperatures, errors, CFS presence and basic device metadata are normalised into the common live-printer contract.
- Refined live-printer presentation with state colour coding, progress bars, temperature/layer/time metric tiles, CFS remaining-percent bars, compact per-printer summaries above loaded filament, and live-printer cards on the main dashboard.
- Creality printers now prefer the Creality local adapter in the Live setup flow and reuse the owned printer's existing local host/IP, while continuing to keep Creality Cloud credentials out of the local monitoring path.
- Added a lightweight 10-second Celery scheduler that respects each live connection's own 10–3600 second poll interval, reserves due polls before queueing and ignores inactive printers or unimplemented adapters.
- Added conservative automatic PrintJob lifecycle mapping: a live source creates a job only when it reports an active print with a filename, multiple adapters converge on the same physical printer/job, explicit terminal states complete/cancel/fail the record, and idle/offline never imply success.
- Added experimental **Bambu Lab local** monitoring over LAN MQTT/TLS with printer state, job/progress/timing, layers, temperatures, HMS warnings, camera metadata and AMS tray/material telemetry; LAN access codes remain server-side.
- Added experimental **PrusaLink** monitoring using its documented local status/job API with HTTP Digest and legacy API-key authentication support.
- Formalised live multi-material observations into the existing provider-neutral printer-slot model so Bambu AMS and Creality CFS live data can update slot state without inventing duplicate physical spools or replacing user-confirmed spool links.
- Added experimental **Anycubic LAN** monitoring for the signed Kobra 3 / S1-generation local protocol, including job/temperature telemetry, local camera metadata and ACE / ACE Pro slot observations without storing cloud credentials.
- Added experimental **FlashForge local** monitoring over the modern port-8898 HTTP API, including job/layer/temperature/error telemetry and provider-neutral material-station slots.
- Expanded the provider-neutral multi-material system vocabulary for Anycubic ACE, FlashForge material stations, Prusa MMU, Sovol and Voron/community toolchanger systems while preserving existing CFS/AMS/QIDI/Elegoo/Snapmaker values.

## v0.7.2 — 2026-10-01

- Expanded the Board Catalogue beyond microcontrollers with first-class SBC and compute-module/SoM classification, curated Orange Pi, ODROID, Radxa, Banana Pi, BeagleBoard, LattePanda, NVIDIA Jetson and Khadas families, SBC-specific technical presentation, and board-type filtering. Added Expansion Boards to Components for HATs, pHATs, Arduino Shields, FeatherWings and host-specific add-ons with structured host/interface compatibility metadata.

- Started the Maker Tags & interactive wiring milestone.
- Added the Maker Tags foundation with owner-scoped QR, NFC and RFID identities that can target inventory items, spools, printers, projects and storage/printing locations.
- Existing physical spool RFID identities migrate into Maker Tags while the spool RFID field remains a compatibility mirror for current integrations.
- Added tag assignment/reassignment, retirement/reactivation and per-tag history without exposing another user's physical identities.
- Added authenticated QR scan links, direct NFC/RFID identity resolution, duplicate identity protection and printable QR label rendering.
- Added a responsive Maker Tags workspace with target selection, filtering, tag detail/history and dashboard status.
- Added the first interactive project wiring workspace with structured board/component/inventory/custom nodes, draggable canvas positioning and pin-to-pin connections.
- Wiring diagrams are owner-scoped to projects, preserve editable structured data, expose catalogue pin hints where available, reject duplicate/self connections and surface cautious shared-pin/common-ground checks.
- Added portable JSON export and SVG wiring snapshots, plus direct navigation from scanned Maker Tags to their tagged MakerVault records.
- Added rule-based electrical sanity checks for interactive wiring: ground/power conflicts, catalogue-backed voltage range checks, UART/I²C/SPI direction mistakes, output-to-output warnings, per-connection validation state and visual error/warning highlighting. Unknown catalogue data remains explicitly unvalidated rather than guessed.
- Refined the wiring editor from live testing: catalogue pins are visible on nodes, used pins are highlighted, wire labels show endpoint pins on the canvas, connections can be edited in place, the lower connection list scrolls correctly, and obvious typed power labels such as GND/5V are checked even when a catalogue pinout is incomplete.
- Expanded Maker Tag acquisition: USB/OTG keyboard-wedge RFID/NFC readers can scan directly into focused identity fields, supported secure-context Android browsers can capture Web NFC tags, and NFC tag details expose/can write the MakerVault NDEF scan URL so normal phone NFC handling (including iPhone) can open the assigned record without browser UID access.
- Added catalogue-aware pin selectors to both ends of a wiring connection. Known board/component/inventory pins can be chosen from a dropdown with role/voltage context while free-text pin entry remains available for incomplete catalogues and custom terminals.
- Fixed catalogue pin selectors for newly-added nodes by carrying board/component pin data into the editor before the first save. Added a standalone Wiring Lab page for experimental diagrams, with later transfer into an owned project while preserving structured wiring data.

- Hardened board-image lookup identity handling so trademark symbols, marketing/SEO suffixes, `[base]` helper labels and manufacturer spacing aliases do not prevent exact catalogue matches.
- Expanded authoritative board-image source discovery across current manufacturer documentation, modern lazy/product-image markup and carefully allow-listed source hosts without weakening SSRF/TLS protections.
- Added a maintained community-source fallback for the generic ESP32-2432S028R CYD while preserving community provenance rather than mislabelling it as manufacturer content.
- Live board-image validation now resolves 43 of 45 targeted boards; the remaining Orange Pi 5 Plus/5 Pro records retain their official sources and fail closed when `orangepi.org` cannot be retrieved rather than accepting a lower-confidence image.
- Follow-up mobile/live testing added searchable Add node catalogue pickers, an always-visible pin selector with safe common-terminal fallbacks, exact pin metadata for ESP32-C3 DevKitM-1 and common WS2812 rings/strips, and immediate GND-to-power/I²C/UART conflict feedback before a wiring diagram is saved.
- Broadened Maker Tags so NFC/RFID reader identities are treated as opaque values unless they are conventional hexadecimal UIDs, added auto-detection across tag kinds plus optional technology hints for NDEF, ISO 14443/15693, LF/UHF and HID readers, and retained legacy spool RFID mirroring only for UID-like values.
- Reworked source-page image selection to reject obvious logos/placeholders/decorative backgrounds, prefer semantically-labelled product photographs, refresh stale remote references for all board types, move Adafruit boards to current Learning System sources, and use Banana Pi's dedicated product-photo documentation pages.

## v0.7.1 — 2026-09-30

- Multi-material printer image maintenance now avoids fuzzy AMS/CFS/MMU searches: only curated manufacturer-backed combo imagery is accepted automatically, while unresolved variants are deferred without consuming the image-search attempt limit.
- Fixed printer catalogue coverage reporting so remotely referenced specialist/manufacturer images count as complete just like board/component remote imagery.
- Printer image enrichment now checks the exact OrcaSlicer machine-model cover asset before fuzzy open-media search, using stored upstream vendor/model provenance and referencing the upstream image remotely rather than copying it.
- Started the Universal Search & Catalogue Completion milestone.
- Added an ownership-safe universal search backend spanning projects, inventory, boards, components, files, 3D models, printers, physical spools and filament products.
- Added persistent shell search with debounced grouped quick results and a dedicated advanced Search page with record-type, project, manufacturer and sorting controls.
- Added regression coverage ensuring private search results remain owner-scoped while shared catalogue records remain searchable.
- Added a live catalogue-completeness audit for boards, components, printer models and filament products, including image/specification coverage percentages and representative missing-data samples.
- Added the catalogue coverage dashboard to Settings → Library updates as the baseline for the focused enrichment pass.
- Extended OrcaSlicer catalogue synchronisation to derive missing printer build volumes from concrete machine profiles and inheritance chains while preserving existing curated specifications.
- Reworked catalogue image maintenance to prioritise the catalogue with the highest missing-image ratio, with explicit `--kind printers|boards|components` targeting for focused passes.
- Improved printer image discovery by trying exact manufacturer/model terms before generic printer wording while retaining open-license and confidence requirements.
- Added per-catalogue/provider image-seeding diagnostics and sample failure reporting, plus detailed Orca vendor-manifest failure output.
- Added a rights-conscious official-manufacturer remote-image fallback for curated printer catalogue entries, starting with Creality K2/K2 Combo. Official images are referenced from the manufacturer/store rather than copied into MakerVault media storage.
- Fixed board/component detail imagery to preserve full aspect ratio in a larger contain-first frame; component images now open in the zoom/fullscreen viewer too.
- Broadened board/component image enrichment with form-factor-aware component queries and remote OpenGraph image fallbacks from already-known catalogue source pages; source-page images remain remote rather than being copied without redistribution rights.
- Added an explicit hierarchical catalogue source policy: manual values → official manufacturer sources → MakerVault curated profiles → specialist catalogues → maintained community sources → open media → generic fallbacks. Lower-authority sources only fill unresolved gaps and source decisions retain a bounded provenance trace.
- Expanded official component references and curated metadata for BME280, VL53L0X, INA219 and ADS1115; known part functions now seed a short description when a component description is otherwise empty.
- Extended the authoritative-source pass to BMP280, SHT31, SHT40, ADXL345, VL53L1X, INA226, W5500, MCP2515, MAX98357A, DS3231 and TMC2209, with manufacturer-backed references where available.
- Added an authoritative-source coverage metric for board/component catalogues and a variant-safe Adafruit Feather ESP32-S3 profile that enriches shared physical/USB facts without guessing flash/PSRAM variant data.
- Continued the component authority pass with manufacturer-backed profiles for BME680, BME688, BMP388, BNO055, MCP23017, PCA9685, DS18B20, NE555, LM358 and LM393.
- Added deterministic generic-component descriptions generated from existing structured type/value/interface metadata, deliberately without inventing manufacturer provenance for generic parts.
- Broadened authoritative source-page image discovery to schema.org/JSON-LD Product imagery and image_src metadata before falling back to open-media search, improving manufacturer-page compatibility without lowering match confidence.
- Structured product-image discovery now follows JSON-LD Product → ImageObject `@id` references and recognises secure OpenGraph/Twitter variants plus lazy-loaded itemprop images; the image-seed generation was bumped so unresolved rows receive one fresh conservative retry.
- Universal Search now carries exact record IDs into Files and the 3D Printing libraries, clears stale local filters, scrolls to the matching file/model/printer/spool/filament record and highlights the target; narrow-screen search spacing and safe-area popover sizing were also tightened.
- Expanded curated board technical profiles for Adafruit Feather RP2040, Adafruit QT Py ESP32-C3, Arduino Leonardo and Mega 2560, and now tracks explicit USB-capability metadata in completeness reporting.
- Removed the unused broad django-allauth `socialaccount` dependency extra after pip-audit flagged OAuthLib CVE-2026-49265; MakerVault now declares only the OIDC client dependencies it actually uses (`requests` and `PyJWT[crypto]`), preserving OpenID Connect login without the vulnerable package.

## v0.7.0.1 — 2026-09-29

- Added the first multi-user ownership foundation: projects, inventory, files, printing locations/integrations, physical spools, owned printers, 3D models and print jobs now carry an explicit owner.
- Added a guarded legacy-data migration that preserves existing project creator attribution and assigns otherwise ambiguous pre-v0.7 private records only when MakerVault can identify a sole/explicit owner safely.
- Added `MAKERVAULT_LEGACY_OWNER_USERNAME` as an upgrade escape hatch for existing installations with multiple accounts and ambiguous legacy private data.
- New private records created through the main MakerVault APIs now record their authenticated owner, including model/file revision workflows and printing imports.
- Added per-user storage profiles, an instance-wide 10 GiB default quota policy, category counters and the authenticated `/api/storage/` usage-summary endpoint as the basis for quota enforcement and the personal storage dashboard.
- Enforced authenticated-owner isolation across private API querysets: lists, detail routes, edits and deletes no longer expose another user's private records, including to staff/superusers through ordinary MakerVault APIs.
- Added cross-owner relationship validation for projects, inventory, files/revisions, printers/locations, spools, model assets, print jobs and material usage.
- Changed project slugs, inventory IDs, printing-location names, integration providers and spool IDs from instance-global uniqueness to owner-scoped uniqueness.
- Isolated printing integrations, scheduled sync jobs and external provider links per user so identical remote IDs can safely exist in different accounts.
- Protected private MEDIA_URL delivery with database ownership checks and removed private user records from the Django admin browser.
- Added two-user regression coverage for list isolation, guessed-UUID 404 behaviour, cross-owner linking and owner-scoped identifiers.
- Enforced effective per-user storage quotas before private uploads can grow persistent storage, including general files, immutable file versions, project files/images and STL/3MF model revisions.
- Project cover replacements are charged only for positive net growth, while immutable revisions continue to count in full.
- Added a personal dashboard storage card showing used/quota capacity, remaining space, Models/3MF, project files, images and other-file breakdowns, plus 80%/90%/full warning states.
- Added superuser-only **Users & storage** administration with account status, aggregate private-record/storage counts, instance default quotas, per-user overrides and Unlimited policies without exposing another user's private filenames or project contents.
- Added guarded account disable/reactivate, private-data purge and account deletion controls; self-lockout actions are blocked and destructive operations require exact username confirmation.
- Added AES-256-GCM authenticated encryption for user-private FileAsset data, project covers and inventory images, using opaque random object names and a key source separated from the media volume.
- Added automatic generation/persistence of the private-storage key in a dedicated Docker key volume, with startup refusal if encrypted blobs exist but the key is missing to prevent accidental key replacement and data loss.
- Added a safe legacy-media migration path: pre-v0.7 plaintext private files remain readable during upgrade and are rewritten to encrypted opaque blobs on startup; failed source objects are retained for retry.
- Authenticated private-media delivery and Model Intelligence now read through the encrypted storage layer, while shared catalogue/reference media remains instance-wide and unencrypted.
- Added encryption regression coverage for opaque naming, authenticated round trips, tamper detection, ownership-checked media delivery and legacy plaintext migration.

- Expanded the built-in generic component catalogue from 180 to 387 entries, adding common starter-kit parts, passives, semiconductors, sensors, displays, communications modules, controls, power modules, connectors, logic ICs, motors and maker hardware.
- Added catalogue regression coverage for representative maker-project staples and raised the minimum component-coverage guard.
- Versioned starter-catalogue records consistently so existing installations receive the expanded catalogue idempotently on startup without replacing user-maintained component data.

- Started the v0.7.0 multi-user isolation and secure-storage milestone.
- Defined shared catalogue data versus private user-owned workspace data as an explicit application boundary.
- Planned per-user storage quotas, personal storage usage reporting, administrator user management and encrypted-at-rest user uploads.


## v0.6.6 — 2026-09-28

- Raised local model-analysis format to version 5 for slicer-aware 3MF metadata.
- Added bounded parsing of slicer metadata/config files embedded inside 3MF packages.
- Detects common slicer applications including OrcaSlicer, Bambu Studio, PrusaSlicer, Slic3r and Cura when their identifying metadata is present.
- Normalises commonly stored printer, print/process and filament profile names.
- Surfaces common stored slicer settings including layer/first-layer height, nozzle diameter, infill density/pattern, wall/perimeter count, top/bottom layers, support state and brim configuration.
- Added a dedicated Slicer metadata section to the Model Intelligence panel with source-file disclosure and explicit guidance that MakerVault is reading saved package metadata rather than running a slicer.
- Slicer metadata parsing is size-bounded and uses safe XML parsing; model files remain local to MakerVault.
- Added regression coverage using an OrcaSlicer-style 3MF project settings package.
- Added a production-style 3MF viewer fallback for Bambu/Orca multi-file packages that the stock Three.js 3MF loader can otherwise render as an empty scene.
- Added multi-plate project structure extraction from `model_settings.config`, including plate membership, object counts, material slots and multicolour detection.
- Multi-plate projects no longer show misleading combined-project orientation or owned-printer-fit guidance; those are reserved for future per-plate evaluation.
- Improved initial/reset camera framing so loaded geometry is centred against both horizontal and vertical viewport dimensions.
- Added interactive **All plates / Plate N** filtering to the 3D viewer for Bambu/Orca-style slicer projects, with automatic re-framing when the active plate changes.
- Plate cards in Model Intelligence now act as viewer controls and show their stored material-slot assignments.
- Slicer-project 3MFs preferentially use MakerVault's project-aware renderer so object placement, plate membership and stored filament colours remain available to the viewer.


## v0.6.5 — 2026-09-28

- Added automatic material-cost estimation for print-history usage rows when a physical spool has a purchase cost and starting filament weight. Manually entered costs remain authoritative.
- Physical spool API records now expose purchase cost, currency and derived cost-per-gram for client-side estimates.
- Added aggregate print analytics for completed success rate, recorded print time, filament consumption, waste and material cost.
- Added per-printer job count, success/failure rate and recorded print-time summaries.
- Expanded recent-print rows with duration, material usage, waste and recorded/estimated material cost.
- Print-history entry shows the calculated spool-cost estimate before saving while allowing an explicit override.
- Cost aggregation is currency-safe: the configured MakerVault currency is totalled separately and other-currency rows are reported as excluded.


## v0.6.4 — 2026-09-28

- Model intelligence analysis now refreshes the selected model in place instead of closing the viewer/manage workflow and returning to the Model Library.
- Added local mesh-topology health checks for boundary edges, non-manifold edges, degenerate triangles and watertightness.
- Added six-way axis-aligned print-orientation analysis using a 45° downward-facing surface heuristic, bed-contact estimate and build height, with a recommended orientation and comparison table in the 3D viewer.
- Large meshes skip topology edge counting above a bounded triangle threshold while retaining the rest of the geometry/orientation analysis.
- Normalised View/Download/Detach and Files/Project action sizing and spacing so download links visually match surrounding buttons.
- Extended the STL/3MF viewer into model management, the global Files library and project file lists.
- Added lazy rendered STL/3MF thumbnail previews in Files and Projects, replacing generic extension badges for viewable 3D assets.
- Model revision rows now provide direct **View** and **Download** actions.
- Added direct **Upload new version** from model management; each upload creates a new immutable ModelRevision/FileAsset pair, preserves the previous revision and runs local geometry analysis automatically.
- Added immutable version lineage for general FileAsset records with **Upload new version** actions in Files and Projects; the newest version is shown normally while previous files remain available from version history.
- Hardened project-file deletion so a protected model-linked file cannot lose its stored bytes before the database protection check completes.


## v0.6.3 — 2026-09-28

- Added an explicit responsive viewport and mobile browser metadata so MakerVault scales correctly on phones and tablets.
- Reworked the application shell below 900px into a sticky, horizontally scrollable touch navigation bar while preserving Administration, Account & Security and Sign out actions on small screens.
- Added app-wide phone breakpoints with safe-area support, 44px touch targets, 16px form controls to avoid iOS input zoom, single-column forms/panels, responsive printer/settings/project layouts and full-screen mobile detail sheets.
- AG Grid catalogue/inventory tables now stay readable on narrow screens using horizontal touch scrolling instead of crushing columns.
- Mobile modals behave as bottom sheets with dynamic-viewport sizing and safe-area padding.
- Removed `ComponentModel.manufacturer` from the database schema; board, printer and filament manufacturer models remain unchanged.
- Removed manufacturer from the component API, search, catalogue table, detail view and add-component form.
- Removed manufacturer metadata from the starter component catalogue and stopped seed jobs from creating component-brand manufacturer records.
- Migration `0020_remove_component_manufacturer` removes the component relation and deletes legacy manufacturer rows that were used only by components, while preserving manufacturers still referenced by boards, printers or filaments.
- Older clients may still submit a legacy `manufacturer` field when creating a component; MakerVault safely ignores it rather than recreating the removed dataset.
- Added regression coverage proving components have no manufacturer field, the API does not recreate legacy brands, and starter seed data no longer creates component-only manufacturers.
- Hardened the component-manufacturer migration sequence for PostgreSQL by separating data cleanup from the schema change, avoiding deferred-trigger conflicts during upgrade.
- Added a follow-up migration that merges duplicate generic components exposed by manufacturer removal while preserving and re-pointing inventory, BOM, file and product-listing references.
- Made starter component seeding tolerant of pre-existing duplicate identities so catalogue startup cannot fail with `MultipleObjectsReturned`.
- Reorganised Settings into dedicated **Library updates** and **3D Printing** tabs, establishing a per-feature settings pattern for future areas of MakerVault.
- Reworked 3D-printing integration cards to use responsive, practical-width columns with wrapping actions instead of compressing four cards into one row.
- Replaced the temporary sidebar “M” mark and text title with the committed MakerVault brand logo, while retaining a compact responsive treatment and version label.

## v0.6.2 — 2026-09-28

- Added a live SimplyPrint REST API adapter using account/company ID plus API-key authentication.
- SimplyPrint API keys are retained server-side in integration configuration and are never returned by the Settings API; the frontend only receives an `api_key_configured` flag.
- SimplyPrint is deliberately **read-only/import-only** in this first build so MakerVault remains authoritative.
- Printer discovery uses persistent provider-neutral `ExternalPrinterLink` records; exact existing MakerVault printer-name matches can be linked without overwriting native model/serial/location/notes.
- Imported printer state records SimplyPrint online/state/group/API/UI/firmware/temperature context in printer profile metadata and surfaces the current SimplyPrint state on the printer card.
- SimplyPrint assigned filament/extruders are mapped into provider-neutral `PrinterFilamentSlot` records without automatically creating MakerVault physical spools.
- SimplyPrint filament UID/NFC/colour/material metadata is retained on discovered slots; exact physical spool links become persistent only after the user explicitly links/creates the spool.
- The existing **Add to inventory / Link existing spool** flow now records exact SimplyPrint filament IDs as `ExternalSpoolLink` mappings for future deterministic syncs.
- Recent SimplyPrint print history imports into native MakerVault `PrintJob` records with status, duration, filename/provenance and aggregate reported filament usage, without guessing which MakerVault spool supplied the material.
- Added manual connection testing, manual Sync now and persistent scheduled sync controls to the SimplyPrint Settings card.
- Legacy SimplyPrint placeholder settings are upgraded from **Planned** to **Not configured** automatically.
- Added regression coverage for credential masking, API-key probe headers, existing-printer linking, no-automatic-spool creation, print-history import and explicit SimplyPrint spool mapping.

## v0.6.1 — 2026-09-28

- Added local STL and 3MF geometry analysis stored on model revisions without requiring a schema migration.
- New model uploads are analysed automatically, while existing revision files can be analysed or re-analysed on demand.
- Geometry intelligence records physical dimensions, triangle/vertex counts, mesh complexity, surface area, approximate volume, units and analysis warnings.
- Added an interactive Three.js STL/3MF viewer with orbit, zoom, pan, reset, wireframe, grid, axes and fullscreen controls.
- Model Library rows show compact geometry summaries and analysis state.
- Added owned-printer build-volume fit checks, including direct fit, XY-rotation fit, oversize and unknown-volume states.
- Model analysis stays local to MakerVault; model files are not sent to an external analysis service.
- Added regression coverage for binary STL, 3MF packages, automatic upload analysis and manual revision re-analysis.

## v0.6.0.5 — stable v0.6.0 baseline

- Fixed Spoolman sync failures caused by high-precision floating-point weights/costs by quantizing imported numeric values to MakerVault field precision before validation.
- Added regression coverage for long-decimal Spoolman remaining weight, initial weight, purchase cost, filament diameter, density and spool weights.
- Added a dedicated **Filament Library** view for saved MakerVault filament products.
- Saved filament products now have an **Edit** action covering manufacturer, product/material identity, colour/appearance, finish/pattern/glow, diameter/density/weights, print temperatures and drying settings.
- Editing a filament product preserves the same database identity, so all existing physical spools continue to reference the corrected product.
- Original catalogue/source provenance is retained when a saved filament product is edited.

## v0.6.0.4 — development revision

- Added confirmed **Delete** actions to the full Spool Inventory and Model Library.
- Spool deletion removes the physical inventory record and provider links while retaining the filament product; nullable printer-slot/history references are preserved without the deleted spool.
- Model deletion removes the model/revision/link records while retaining shared MakerVault FileAsset records and print-history entries.
- Added explicit delete permissions to the frontend configuration so destructive controls only appear for authorised users.
- Hardened Spoolman sync error handling so unexpected failures no longer leave a stale **Connected** status.
- Spoolman HTTP failures now include the API's returned validation/error message when available, making per-spool sync failures diagnosable from the Settings UI.
- Added regression coverage for deletion semantics, Spoolman unexpected exceptions and Spoolman API validation-error reporting.

## v0.6.0.3 — development revision

- Added an optional OrcaSlicer-backed 3D-printer catalogue synchroniser using Orca's vendor `machine_model_list` manifests.
- Expanded catalogue maintenance with a dedicated **3D printer catalogue** toggle, scheduled refresh and server-level enable/disable setting.
- Fresh/sparse MakerVault installations perform a best-effort OrcaSlicer catalogue expansion during startup; populated catalogues rely on the normal persistent maintenance schedule.
- OrcaSlicer catalogue imports are idempotent, preserve source/ref/vendor-version provenance and never delete local printer models or overwrite populated MakerVault hardware specifications.
- Normalised Orca manufacturer naming (including Bambu Lab/QIDI/ELEGOO aliases) and collapse Creality `_CFS-C` slicer variants into the base printer model plus optional CFS compatibility.
- Bambu Lab model imports are marked as AMS-family compatible while the actual installed AMS/AMS Lite hardware remains an owned-printer setting.
- Added printer-catalogue model/manufacturer coverage counts to Settings so catalogue growth is visible after a sync.
- Printer catalogue enclosure state now supports unknown, preventing name-only upstream records from being incorrectly labelled as open-frame printers.
- Added OrcaSlicer AGPL-3.0 catalogue-source attribution to MakerVault's third-party notices.

## v0.6.0.2 — development revision

- Separated printer-model multi-material compatibility from the hardware actually installed on each owned printer.
- Added per-printer add-on controls such as Creality CFS / Bambu AMS installed, with safe removal that retires stale live slot assignments.
- CFS synchronisation now only targets active printers where the compatible CFS add-on is explicitly installed.
- Existing printers with previously discovered non-generic multi-material slots are migrated as having the add-on installed so current setups keep working.
- Added separate printer catalogue images for bare printers and printer + multi-material/Combo configurations.
- Printer cards automatically prefer the Combo/add-on image when the owned printer has the add-on installed, with fallback to the bare-printer image.
- Catalogue image maintenance now searches and caches bare and Combo/add-on printer images independently with separate open-media attribution metadata.

## v0.6.0.1 — development revision

- Introduced four-part development build versions so iterative v0.6.0 work can be identified precisely without advancing the v0.6.1 feature milestone.
- The running version is now sourced centrally by the backend and displayed dynamically in the MakerVault sidebar/About page.
- Repaired pre-v0.6.0.1 CFS slot links: live colour/material/vendor conflicts always detach an incorrect physical spool, while compatible legacy links are retained and marked for future syncs.
- Added printer-catalogue image fields and extended MakerVault's open-licensed Wikimedia/Openverse image seeder and attribution register to 3D-printer models.
- Added compact printer-model thumbnails beside owned printer entries with a neutral fallback when no confidently matched open image is available.

## v0.6.0 — milestone baseline

- Replaced the 3D Printing placeholder with the first native printing/model workspace.
- Added provider-neutral external spool links so MakerVault spools can map to optional services such as Spoolman or SimplyPrint without making those services required.
- Added provider-neutral printer filament slots for Creality CFS, Bambu AMS and future multi-material adapters.
- Reworked print material tracking into multi-spool material usage rows, preserving legacy print consumption data while supporting CFS/AMS-style multi-material jobs.
- Added ModelRevisionAsset links so STL/3MF/CAD assets reuse existing FileAsset records instead of duplicating storage.
- Migrated legacy direct ModelRevision file fields into FileAsset links without duplicating stored bytes, leaving FileAsset as the single revision-file system.
- Added native create APIs/UI for printers, filament products, physical spools and 3D models.
- Added dedicated 3D-printer and filament manufacturer catalogues so printing data no longer reuses board/component manufacturers.
- Added an owned-printer catalogue with active/inactive state, reusable locations, local host/IP metadata and manufacturer-filtered printer model selection.
- Added starter printer specification profiles that can populate build volume, nozzle size, enclosure and multi-material capabilities when adding an owned printer.
- Added reusable printing/storage locations and structured spool placement at either a storage location or an owned printer.
- Added direct STL/3MF upload from Add Model on desktop or mobile; MakerVault creates the model, initial revision and FileAsset link in one workflow.
- Fixed Add Spool to load the current native filament catalogue directly instead of relying on potentially stale page data.
- Moved optional Spoolman, Creality CFS, SimplyPrint and future multi-material adapter status cards into the main Settings area.
- Added configurable Spoolman endpoint/sync direction and connection testing, plus CFS readiness status based on registered compatible printers.
- Physical spool IDs are now allocated automatically as `SPL-####` and are no longer entered manually.
- Added real Spoolman inventory synchronisation with native spool/link creation, remote weight/location updates and safe linked-record export for bidirectional mode.
- Added a read-only local Creality CFS adapter using the K-series WebSocket `boxsInfo` feed to discover loaded slots, filament metadata and RFID-derived remaining percentage.
- Added optional unique RFID/tag identity to physical spool records so otherwise identical reels can remain distinct. Creality CFS material/profile codes are deliberately not treated as physical tag serials: CFS now respects exact colour when suggesting filament products and requires explicit user confirmation to link/create the physical spool for a loaded slot.
- Added per-integration `Sync now`, optional scheduled background sync, configurable sync interval, last/next sync timestamps and persisted sync results.
- Replaced the hard-coded 3D Printing integration roadmap cards with a compact status strip that only shows integrations the user has enabled, including connected/disconnected/error state.
- Added dedicated filament manufacturer/material selectors and manufacturer-product suggestions backed by the open SpoolmanDB catalogue, with custom values retained as a fallback.
- Added native filament appearance fields for opaque, translucent and transparent materials.
- Added a visual filament colour palette, custom colour/hex selector and transparency preview for manual filament creation.
- Added an optional SpoolmanDB browser with search, source-record preview and import into native MakerVault filament products.
- Preserved SpoolmanDB multi-colour, transparency, finish, pattern, glow, temperature, weight and source-provenance metadata during import.
- Added model revision creation and existing MakerVault file attachment/detachment workflows.
- Protected model-linked files from deletion until they are detached from the revision.
- Added PostgreSQL regression coverage for printing overview, native CRUD, external spool identity, revision file reuse and project/file integrity.
- Spoolman and Creality CFS have live adapters; SimplyPrint and the remaining future multi-material integrations stay optional/planned while MakerVault remains standalone-first.


## v0.5.0

- Added first-class project bill-of-materials management for catalogue boards, catalogue components and custom materials.
- Added quantity-aware BOM allocation records so physical inventory can be allocated without mutating or duplicating stock records.
- Added migration 0005, including best-effort conversion of legacy BOM inventory links into allocation records.
- Projects now show BOM line counts, required/allocated/remaining quantities, allocation status and estimated BOM cost.
- Added create/edit/remove BOM controls and allocate/adjust/release inventory workflows inside the project workspace.
- Inventory now exposes total quantity, BOM-allocated quantity and free quantity in both the grid and detail view.
- Allocation operations use database transactions and row locks to prevent concurrent over-allocation.
- Added data-integrity guards preventing BOM over-allocation, stock over-allocation, incompatible project assignment, repair/retired status while allocated, stock quantity reductions below allocations, and deletion of allocated inventory.
- BOM allocation and release events are recorded in inventory lifecycle history.
- Added BOM allocation administration views and extensive API/integrity/permission tests.
- Existing project files, standalone Files workflows and catalogue maintenance remain unchanged.


## v0.4.3

- Added direct uploads from the Files page so FileAsset records no longer require a project.
- Standalone files use the same established MakerVault extension allow-list and authenticated storage rules as project assets.
- Added Standalone as the default project choice for direct file uploads, with optional project assignment at upload time.
- Added a Standalone files filter to the global Files library.
- Added file management from the Files page so an existing asset can be attached to or detached from a project without re-uploading or duplicating the stored file.
- Added direct standalone file removal with stored-file cleanup.
- Added FileAsset permissions to the SPA configuration for role-aware upload/manage controls.
- Added API tests for standalone upload, existing extension validation, project attachment without duplication and stored-file deletion.
- No database migration is required.


## v0.4.2

- Added project file uploads using the existing FileAsset model without a new database migration.
- Project files are grouped by source code, firmware, executable/binary, CAD, STL/mesh, 3MF/slicer, PCB, wiring/schematic, document, archive and other categories.
- Added automatic file-category suggestions in the upload UI while keeping the category user-editable.
- Added file version and description metadata, original filename/size metadata and SHA-256 hashing.
- Non-image project assets continue to use MakerVault's authenticated download-only media delivery.
- Added project file removal with stored-file cleanup.
- Added project repository links for GitHub, GitLab, local and other repositories, including default branch metadata.
- Replaced the placeholder Files page with a cross-project categorized asset browser that reuses the same FileAsset records and links back to the owning project.
- Project cards and detail metrics now show digital asset/repository counts alongside inventory and photos.
- Added project asset API tests for upload validation, hashing, detail serialization, deletion and repository links.
- Added docs/ROADMAP.md as the canonical current milestone reference.


## v0.4.1

- Added persistent automatic catalogue-maintenance scheduling with a default 24-hour interval.
- Added Celery Beat inside the existing MakerVault application container; no extra Docker service is required.
- Added an administrator-only Settings page for catalogue maintenance.
- Schedule interval is configurable from 1 to 720 hours and persists in PostgreSQL across container rebuilds/restarts.
- Added separate toggles for technical board-data checks and catalogue-image checks.
- Added a Run now control for immediate manual maintenance without changing the saved schedule.
- The scheduler queues existing enrichment/image jobs with a forced source retry on the configured cadence, while preserving locks, licence/confidence checks and user-value protection.
- Removed the old behaviour that queued catalogue enrichment on every container restart.
- Environment flags ENRICH_BOARD_CATALOGUE and SEED_CATALOGUE_IMAGES remain server-level hard disables that the GUI cannot override.
- Added last-run, next-run and trigger metadata to the settings view.
- Added migration 0004 for the singleton catalogue maintenance settings record.


## v0.4.0

- Replaced the placeholder Projects page with a full project workspace.
- Added project create/edit/detail APIs and responsive project cards/detail drawer.
- Added project notes, tags and reference URL fields with migration 0003.
- Added project status, start/completion dates, descriptions and build notes.
- Added project cover image upload/removal using MakerVault's sanitised local WebP pipeline.
- Added project photo gallery storage through existing FileAsset records.
- Added assigned physical inventory visibility inside project details.
- Added project inventory-cost rollups from assigned physical inventory purchase prices.
- Added project permissions to the SPA configuration for role-aware controls.
- Added a reusable image viewer/lightbox with zoom, pan, fit/reset and browser fullscreen.
- Board catalogue images now open directly in the image viewer; project cover/gallery images use the same viewer.
- Prepared the project workspace for follow-on catalogue maintenance, project file/repository workflows, and BOM/inventory allocation.


## v0.3.8

- Added explicit per-field technical specification state: known value, unknown, or not applicable.
- Unknown fields remain blank in the UI and are retained in a backend enrichment backlog instead of being confused with unsupported capabilities.
- Known unsupported capabilities render as N/A; explicit negative capabilities such as Native USB can render as No.
- Added persistent technical_unresolved_fields and technical_field_status metadata to board specifications without a database migration.
- Curated board profiles can now mark capabilities as not applicable using authoritative board/family knowledge.
- Added initial N/A coverage for common Arduino and Raspberry Pi Pico variants.
- Added explicit negative AVR capability facts such as no native USB on ATmega328P/2560/4809 and zero DAC channels.
- The Refresh specs action now applies all available enrichment layers to every board, not only ESP-family boards.
- Enrichment state is versioned so future source adapters can revisit only unresolved fields.
- No database migration is required.


## v0.3.7

- Rendered all MakerVault modals through a React portal at the document root so drawers, AG Grid and overflow/stacking contexts cannot overlap them.
- Fixed the board image-management modal so catalogue/grid content no longer renders through the dialog.
- Reworked board/detail image sizing to preserve the full source image at arbitrary aspect ratios.
- Catalogue images now use intrinsic dimensions with max-width/max-height containment instead of stretching into fixed-size image boxes.
- Added responsive hero/image-manager frames that scale cleanly across desktop, tablet and mobile without bottom-cropping.
- No database migration is required.


## v0.3.6

- Added broad curated technical profiles for common ESP32/ESP8266, RP2040/RP2350, Arduino/AVR, SAMD21, RA4M1 and Teensy hardware.
- Added board-specific profiles for common Super Mini, Seeed XIAO, Waveshare Zero, Raspberry Pi Pico and Arduino variants.
- Enriched common component records with additional part-level function, interface, address, channel and protocol metadata.
- Starter catalogue upgrades remain idempotent and fill missing fields without replacing populated user values.
- Board catalogue enrichment now applies curated profiles to all board records before optional ESPBoards enrichment.
- Added versioned ESPBoards retry tracking so unmatched boards are not fetched on every restart.
- Added Openverse as a second open-licensed image discovery source after Wikimedia Commons.
- Openverse results are limited to CC0/Public Domain, CC BY and CC BY-SA metadata and preserve creator/source/licence attribution.
- Improved board/component image queries and automatically re-attempt missing images previously tried by older seeder versions.
- Added a refresh-catalogue Make target for a full technical-data and image refresh.
- Improved small flash-size formatting and expanded visible board technical fields.
- No database migration is required.


## v0.3.5

- Renamed the main navigation shortcut from Security / MFA to Account & Security.
- Cleaned up the OIDC provider form layout and fixed the encoded <provider-id> callback placeholder.
- Production startup now fails closed when DJANGO_SECRET_KEY is missing, default, or too short.
- Health-check failures no longer return internal exception details to unauthenticated callers.
- GUI-managed OIDC issuer URLs require HTTPS by default; insecure issuers require an explicit server-admin opt-in.
- X-Forwarded-Host trust is now a separate opt-in rather than being enabled with all proxy headers.
- Arbitrary remote catalogue-image fetching is restricted to administrators; editors may still upload local image files.
- Added pip-audit, Bandit, npm audit, Django --deploy and Trivy container-image checks to CI.\n- Raised msgpack to 1.2.1+ and setuptools to 78.1.1+ after the first container scan identified high-severity fixed vulnerabilities in the cached runtime image.
- Reduced the recommended request-body limit in .env.example to 64 MiB for the current feature set.
- No database migration is required.


## v0.3.4

- Grouped account controls under an explicit Account & Security navigation heading.
- Added administrator-only GUI management for OpenID Connect identity providers.
- GUI providers use django-allauth SocialApp records in PostgreSQL rather than writing MakerVault's .env file.
- Added create/edit/remove and enable/disable controls for OIDC providers.
- Displays the exact OIDC callback URI required by the external identity provider.
- Supports per-provider PKCE, UserInfo fetching and automatic user provisioning settings.
- Client secrets are never displayed after storage; leaving the field blank during edits preserves the current secret.
- Existing environment-backed OIDC configuration remains supported as a read-only bootstrap/fallback provider.
- No database migration is required.


## v0.3.3

- Replaced django-allauth's unstyled default account layout with a MakerVault-branded responsive account/security shell.
- Styled account email, password, account connections, logout and MFA pages consistently with the main application.
- Kept django-allauth's existing TOTP, WebAuthn/passkey and recovery-code security flows intact.
- Added responsive navigation back to MakerVault and account settings.
- Preserved allauth JavaScript hooks required for WebAuthn and account-management actions.
- No database migration is required.


## v0.3.2

- Reworked the board detail view into a genuinely responsive layout.
- Uses a wider side-by-side detail pane on large desktops, an overlay drawer at medium widths, and a full-screen sheet on mobile.
- Removed dependence on the old fixed 350px board-detail layout.
- Board images now scale within a bounded responsive hero area without distorting their aspect ratio.
- Board title/actions, badges, specification grids, compatibility, links and provenance adapt independently to available width.
- Specification grids retain a consistent two-column matrix on desktop/tablet and collapse cleanly to one column on small mobile screens.
- Prevented the catalogue grid from being pushed far below the page when opening details at intermediate resolutions.
- No database migration is required.


## v0.3.1

- Standardised board detail specification tables so every board shows the same fields in the same order.
- Missing values now display as an em dash instead of collapsing sections or changing table height.
- Core and technical specification sections now use the same two-column layout.
- Preserved the two-column matrix in narrow board-detail panes for consistent comparison between boards.
- No database migration is required.


## v0.3.0

- Added full clickable physical inventory detail records.
- Added an inventory edit workflow for project, status, location, identifiers, purchase data, supplier, notes and quantity.
- Added persistent inventory lifecycle/history records with the user, timestamp and before/after values.
- Project assignments/unassignments, status changes and location changes receive dedicated lifecycle events.
- Preserved fast spreadsheet-style inline editing while making rows openable for deeper management.
- Added a database migration for the new InventoryHistory model.
- Expanded ESPBoards parsing for technical facts including CPU cores/clock, SRAM, ADC/DAC, UART, SPI, I2C, PWM, pin count, operating voltage and native USB hints.
- Added automatic background technical-spec enrichment for supported ESP-family catalogue boards.
- Added per-board "Refresh specs" action and richer technical detail display/source links.
- Kept technical data enrichment separate from third-party image licensing.
- Added migration consistency checks to CI.


## v0.2.3

- Licensed MakerVault source code under GNU AGPL v3.0 or later.
- Added THIRD_PARTY_NOTICES.md covering runtime media and bundled open-source dependencies.
- Added an About / Licences & Attribution page with a source-code link, warranty notice and live media attribution register.
- Added an attribution API covering cached/source-linked board and component images.
- Tightened Wikimedia Commons automatic image acceptance to CC0/Public Domain, CC BY and CC BY-SA only.
- Explicitly rejects NonCommercial and NoDerivatives Commons variants from the default automatic path.
- Automatic ESPBoards image caching is now disabled by default because its own board illustrations are CC BY-NC 4.0; it remains an explicit non-commercial opt-in.
- Added public in-app endpoints for the AGPL text and third-party notices.
- No database migration is required.


## v0.2.2

- Added automatic background image seeding for starter board and component catalogue records.
- ESP32-family boards prefer matched ESPBoards.dev pages and locally cache their board image where available.
- Added a Wikimedia Commons fallback for boards/components using raster results with accepted free-license metadata.
- Stores image provider, source page, query, license and author provenance with the catalogue record.
- Automatic image work is queued to Celery so application startup remains fast.
- Added configurable per-run limits and retry intervals.
- Existing local/custom images are never overwritten.
- Deliberately removed images are marked as opted out so automatic seeding does not restore them.
- Added seed_catalogue_images management/Makefile commands and source-resolution tests.
- No database migration is required.


## v0.2.1

- Expanded the curated starter catalogue to 65+ board definitions and 130+ common maker components.
- Added broader board-family coverage including Waveshare, LilyGo, Heltec, Olimex, Elecrow and DFRobot alongside existing families.
- Added structured component metadata for type, interface, voltage/input, package/form factor and category-specific attributes.
- Added component detail panes with searchable/filterable catalogue columns.
- Added catalogue image upload for boards and components.
- Added secure HTTPS remote-image caching with private/reserved network blocking, redirect revalidation, size limits and Pillow decoding.
- Catalogue images are sanitised and stored locally as WebP files under MakerVault media storage.
- ESPBoards imports now make a best-effort attempt to cache their product image locally.
- Added a cache_catalogue_images management command for existing records with remote image metadata.
- Added catalogue integrity and image-sanitisation tests.
- No database migration is required for this release.


## v0.2.0

- Added a first-class Board Catalogue page with filtering, board details, connectivity and compatibility information.
- Added an idempotent starter catalogue covering common Espressif/ESP8266, Raspberry Pi/Pico, Arduino, Seeed XIAO, M5Stack, Adafruit, SparkFun and Teensy boards.
- Added a starter component catalogue with common passives, displays, sensors, audio modules, controls, power modules, connectors and motor hardware.
- Added manual board and component creation from the main React interface.
- Added physical inventory creation with automatically generated IDs such as MCU-0001 and CMP-0001.
- Added spreadsheet-style inline editing for inventory quantity, status, assigned project, location, purchase cost and supplier.
- Added authenticated board/component/inventory/project APIs with Django permission checks.
- Added the first URL importer adapter for ESPBoards.dev with a preview-before-commit workflow.
- Added importer SSRF protections: HTTPS/host allow-listing, public-address checks, redirect validation, content-type checks, timeouts and a 4 MiB response cap.
- Added remote catalogue image/reference support through imported board metadata.
- Added CSRF-cookie initialization for the SPA write APIs.
- Added a MakerVault favicon.
- Added GitHub Actions checks for Python compilation/importer tests, the Vite frontend build and the production Docker image build.

## v0.1.1

- Made the published MakerVault HTTP port explicitly configurable with MAKERVAULT_PORT.
- Changed the example/default host port from 8000 to 8765 to reduce conflicts with common self-hosted services.
- Kept the container-internal Gunicorn port at 8000; only the host-side published port changes.
- Added Git repository guidance and line-ending attributes.
- Added make rebuild-app to rebuild/recreate only the MakerVault application service.
- Added make update for a fast-forward Git pull followed by an application-only rebuild.

## v0.1.0

- Initial MakerVault Docker/Django/PostgreSQL/Redis foundation.


