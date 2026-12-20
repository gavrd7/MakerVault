# MakerVault roadmap

_Reconciled for v1.9.7_

**MakerVault integrates eight self-hosted native slicing engines.** Anycubic Slicer Next and UltiMaker Cura use the same Workbench as the earlier engines. Physical printer compatibility and print-start verification remain separate from native G-code qualification.

This roadmap separates delivered functionality, outstanding validation and future implementation. The [README](../README.md) describes the current application; [CHANGELOG.md](../CHANGELOG.md) records changes.

## Delivered milestones

| Version | Delivered scope |
| --- | --- |
| v0.4.x | Project workspaces, persistent maintenance scheduling, project files/repositories and standalone Files |
| v0.5.0 | Bills of materials, quantity-aware inventory allocation and allocation history |
| v0.6.0 | Printers, physical spools, filament products, model revisions, print history, Spoolman and Creality CFS |
| v0.6.1 | Local STL/3MF analysis, interactive 3D viewer and printer-fit checks |
| v0.6.2 | Optional read-only SimplyPrint imports, requiring suitable account/API access |
| v0.6.3 | Responsive UI, manufacturer-neutral generic components and application branding |
| v0.6.4 | Immutable file versions, model revision uploads, thumbnails, mesh checks and orientation guidance |
| v0.6.5 | Material-cost estimates and print-history analytics |
| v0.6.6 | Slicer metadata, multi-file/material-aware 3MF rendering and plate selection |
| v0.7.0.1 | Owner isolation, administrator quotas, private-file encryption and legacy migration |
| v0.7.1 | Universal search, catalogue coverage, enrichment and image/provenance improvements |
| v0.7.2 | QR/NFC/RFID Maker Tags, Wiring Lab and catalogue-quality work |
| v0.7.3–v0.7.3.2 | Local printer adapters, multi-tool monitoring, opt-in controls, live summaries and sourced filament estimates |
| v0.8.0 | Explicit retained printed-part batches, projects/locations/states, replacements and Maker Tags |
| v0.9.0–v0.9.0.2 | Camera discovery/setup, HTTP images, Creality WebRTC, automatic compact dashboard/printer feeds and fullscreen |
| v1.6.0 | Owner-scoped G-code Library, review and explicitly authorised printer submission |
| v1.7.0–v1.7.2 | Self-hosted slicer foundation and OrcaSlicer, Creality Print and Bambu Studio engines, native profiles and modifier support |
| **v1.7.3** | **Native PrusaSlicer 2.9.7** (MMU/XL/INDX tool mapping and signed editing), adaptive full-plate preparation, complete large G-code preview, external 3MF geometry import, accurate geometry thumbnails and dynamic engine profiles |
| **v1.7.4** | **Snapmaker Orca and Elegoo Slicer** join the shared workbench; reviewed Orca 2.5.3 alongside 2.5.0, official Prusa Flathub runtime, refreshed native catalogues, Generic filament search and a consistent Compose slicer service |
| v1.7.7 | Anycubic Slicer Next in the shared Workbench with reviewed native runtime options |
| v1.8.0 | Larger model inputs and improved slicer reliability |
| v1.8.1 | Official signed UltiMaker Cura on Linux AMD64, native profiles, shared Workbench controls and private G-code review |
| v1.8.5 | Project cloning and reusable project/BOM templates, stock-aware BOM alternatives, and incoming orders with receiving, invoices and tracking |
| v1.9.0 | Opt-in workshop alerts, notification delivery history and administrator SMTP settings |
| v1.9.1 | Personal appearance palettes and colour modes, desktop navigation icons, mobile layout polish and printer-profile build plate defaults |
| v1.9.2 | Faster slicer startup and model preparation, progress reporting and verified K1 submission |
| v1.9.3 | External 3MF project import, mapped Creality CFS submission for eligible K2/K2 Plus jobs, reviewed OrcaSlicer 2.5.4, and workbench controls |
| v1.9.4 | Engine installation hotfix: signed Cura packages, upstream profile matching and a consistent engine-management permission |
| v1.9.5 | More responsive Engine Manager, lower overhead for large slices and clearer Cura filament choices |
| v1.9.6 | Faster everyday views, clearer engine lists, more resilient catalogue refresh and legacy backup compatibility |
| v1.9.7 | Spoolman sync ignores archived spools and respects deletions in MakerVault |

### Live printer monitoring

Implemented sources include Creality local, Moonraker/Klipper, OctoPrint, Bambu Lab local, PrusaLink, Anycubic LAN and FlashForge local. Elegoo, QIDI, Sovol, Snapmaker U1 and Voron profiles reuse Moonraker where compatible firmware exposes it.

K2 monitoring and K1 monitoring through both Creality and Moonraker have owner confirmation. Other manufacturer/model combinations remain experimental, even where fixtures and automated tests pass. Standard numbered extruders and active-tool reporting are implemented in the shared Moonraker adapter; this does not imply every toolchanger or multi-material system is supported.

Creality, Moonraker and OctoPrint expose optional Pause, Resume and confirmed Cancel with per-source opt-in, ownership/editor checks and dispatch protections. Control hardware validation is separate from monitoring. G-code start and upload are now available as separately permissioned, explicit workflows for implemented printer-file adapters; this does not enable arbitrary movement, heating or raw G-code commands. Unsupported adapters remain monitoring-only.

### Filament accounting and printed parts

- Print history and accounting operate independently of saved models and retained parts.
- Printed parts are created explicitly; automatic part creation is not enabled.
- Supported plain-G-code gram metadata and Moonraker extrusion/metadata estimates retain provenance. Manual usage takes precedence; missing information remains unrecorded.
- Full-file estimates apply only to successful prints. Polling does not repeatedly accumulate the same usage.
- Automatic estimates do not deduct spool stock or infer per-spool allocation, purge/waste or cost.

### Camera milestone — complete for the agreed v0.9 scope

- Camera setup is separate from live telemetry and is offered as an optional second step after adding a live source.
- Visible dashboard and 3D Printing cards automatically show the most recently configured enabled camera. Selection is stored on the server and changed in setup.
- Normal viewing shows the feed and Fullscreen. Off-screen/hidden-page feeds pause; browser media requests are queued to support multiple visible previews.
- HTTP snapshots and MJPEG-derived frames refresh at approximately 1 fps. Creality's native K1/K2 WebRTC is ingested by MakerVault's compatibility relay and served as authenticated same-origin HLS/fMP4. Browser LAN/VPN access to the MakerVault application is sufficient; the printer video port need not be exposed to the browser.
- Discovery covers stock K1/K2 WebRTC and legacy K1 direct/Helper Script MJPEG presets, Moonraker, OctoPrint, applicable PrusaLink APIs and recognised Anycubic/FlashForge HTTP URLs.
- Owner-scoped media access, same-host validation, DNS pinning, TLS/redirect controls, bounded reads and URL/token redaction are implemented.

The owner confirmed simultaneous stock K1/K2 same-origin WebRTC previews on 5 November 2026 and accepted the compact layout. This does not close every firmware, route, reconnect, security or browser check. Those remain in [hardware validation issue #37](https://github.com/gavrd7/MakerVault/issues/37).

## v1.0 — released

v1.0 consolidates the existing feature set. The release gates were completed on 3 October 2026, including representative off-server recovery and a clean install on a separate Debian/Docker host.

| Order | Workstream | Completion evidence |
| --- | --- | --- |
| 1 — complete | Backup and recovery | Managed backup creation/validation/download, guarded restore, CI recovery rehearsals and a representative real-installation restore on a separate host have passed. |
| 2 — complete | Installation and upgrades | Deployment preflight, representative real upgrade and clean beginner install smoke test have passed. |
| 3 — complete | Reliability and security | Authentication/permissions, uploads/quotas, diagnostics, destructive actions, dependency audits, static security checks and container scanning are covered by the v1 hardening pass and CI. |
| 4 — complete | UI, accessibility and documentation | Mobile/desktop consistency, keyboard focus handling, reduced-motion support, auth branding and current documentation have received the final v1 pass. |
| 5 — complete | Stable release | [The v1 acceptance checklist](V1_ACCEPTANCE.md) is complete; Docker/dependency/security and guide builds are green and the stable release is ready to tag/publish. |

Recovery verification now includes the read-only private-file audit, synthetic Docker dump/archive/restore rehearsal for named volumes and bind mounts, and the managed backup path that runs inside the existing MakerVault worker. The standard workflow creates one managed `.mvbackup` bundle, re-validates it before recovery and provides a guarded restore helper for both same-server rollback and off-server disaster recovery. The web process never receives the Docker socket.

A representative real-installation restore on a separate host passed on 3 October 2026, including deployment-configuration review and private-storage/ownership audits. The clean-install smoke test passed on 3 October 2026 and completed the final owner-run v1.0 gate.

Supported deployment guidance centres on the supplied Linux Docker Compose stack: application/worker, PostgreSQL and Redis. Broader NAS/ARM/desktop compatibility and minimum resource claims need evidence before being advertised.

Experimental adapters may remain explicitly experimental at v1.0. Absence of development hardware does not justify claiming full support or blocking unrelated stable functionality indefinitely.

## v1.6.0 — G-code library and explicit printer submission

- Owner-scoped plain-text G-code assets in Files and Model Library, bounded code inspection, XY toolpath sample visualisation and save-as-new-version editing; G-code can link to a project and model revision.
- **3D Printing** includes a shared G-code library and per-printer **Start print / G-code** workflow: save a new upload, choose an existing MakerVault file, or browse files already stored on a printer. Upload-only never starts a print. Start requires separate confirmation and live printer readiness.
- Native K1/K2 LAN G-code file handling, generic Moonraker and OctoPrint storage/start, and experimental PrusaLink/FlashForge routes are implemented with per-adapter checks. Bambu is read-only FTPS browsing with explicit pinned certificate; proprietary upload/start remains disabled. Other manufacturer protocols stay unsupported until verified.
- K1 native file discovery and print start were observed on clean stock firmware, after modified K1 firmware repeatedly rebooted using both MakerVault and the printer itself. This isolates an environment-dependent printer issue but is not a universal firmware compatibility guarantee. K2 native upload and Moonraker start are physically tested; proprietary K2 mapped CFS start needs controlled verification.
- K1/K2 native cameras use the same MakerVault WebRTC/HLS relay. Older K1 Helper Script MJPEG presets remain available. One-shot print journal, state rechecks, unknown-outcome handling, owner permissions and model-identity mismatch checks apply.
- **Not delivered:** self-hosted slicing engine, arbitrary G-code execution, automatic spool deduction, binary BGCODE text tooling or universal firmware/printer coverage.

See [G-code implementation and testing](development/gcode-library-and-print-submission.md) and [printer storage routing](development/printer-storage-routing.md).

## Outstanding validation

[Issue #37](https://github.com/gavrd7/MakerVault/issues/37) remains open for:

- Representative Bambu/AMS, PrusaLink, Anycubic/ACE, FlashForge and Moonraker manufacturer hardware.
- Optional Pause/Resume/Cancel independently of monitoring.
- Multi-tool and material-slot correctness, reconnect/stale behaviour and duplicate-history prevention.
- Filament estimate accuracy and provenance on actual jobs.
- Camera route/firmware/browser coverage, authentication, reconnect/cleanup and HTTPS access.

Confirmed K1/K2 results stay recorded separately from unchecked tests. Automatic tests validate contracts and regressions, not all hardware behaviour.

## Future implementation backlog

These are not delivered capabilities or mandatory additions to the v1.0 scope:

- Native Bambu camera transport, cloud camera APIs, full-rate streaming, generic RTSP/HLS/WebRTC relaying and separate camera hosts.
- Additional reliable manufacturer-reported filament weights, archived/binary G-code and explicit per-tool/spool allocation.
- Prusa MMU telemetry and manufacturer-specific material/toolchanger systems not exposed by current adapters; custom-named Klipper tools and older/non-compatible protocols.
- Further model/file intelligence, catalogue enrichment and workflow improvements where real use establishes value.
- Import/export and data portability improvements identified during the v1 review.
- **Customisable theming and appearance** ([issue #124](https://github.com/gavrd7/MakerVault/issues/124)): user-selectable System/Light/Dark modes, curated colour palettes and modest interface styles via Settings → Appearance; live preview, reset to default, persisted user preferences and accessibility/contrast safeguards. Audit and centralise styling tokens first; preserve the current look as default. Future optional enhancement after filament-drying and reusable-spool work, not part of the active drying-data PR.

Printer maintenance logs, schedules and reminders were removed from the planned milestone at the owner's request. Camera development replaced that scope; maintenance is not silently reintroduced here.

## v1.7.x — MakerVault Slicer (delivered)

**v1.7.0–v1.7.2** established the self-hosted, four-container slicer service, independently managed OrcaSlicer, Creality Print and Bambu Studio native engines, native printer/process/filament profiles, MakerVault's responsive workbench and native modifier/painting tools.

**v1.7.3** completes the fourth engine, **PrusaSlicer 2.9.7**, within the existing editor and engine store. Verified features include profile-driven MMU/XL/INDX tools, signed multi-swatch and multi-model painting, native modifiers/negative volumes, supported support/seam/fuzzy painting, G-code validation, large/varied plates, complete large G-code previews, external 3MF geometry imports and source-accurate thumbnails. The Prusa MMU multicolour object-specific variable-layer-height limitation is retained because the native pinned binary does not produce safe output; physical tool pickup and printer-start confirmation are independent hardware checks.

The six integrated native engines run on the self-hoster's own resources in v1.7.4. The responsive workbench, Library and printer monitoring remain available independently of cloud services. The Slicer container is still **Linux AMD64 only**; do not interpret application ARM64 support as native slicer engine compatibility.

**v1.7.4** adds Snapmaker Orca and Elegoo Slicer, reviewed OrcaSlicer 2.5.3 alongside 2.5.0, verified Prusa Flatpak distribution and shared model/filament search improvements. The merged engine-specific restrictions and hardware validation boundaries still apply.

See the [v1.7.4 release guide](V1_7_4_RELEASE_GUIDE.md), the [v1.7.3 release history](V1_7_3_RELEASE_GUIDE.md), [current slicer guide](guide/3d-printing/slicer.md) and [Prusa native acceptance](development/prusa-makervault-parity.md). The original [v1.7.0 beta plan](development/slicer-v1.7-beta-release-plan.md) is historical.

## Future FDM workflow additions

Slicing itself is delivered. Future native engine integrations require independent CLI/profile/version acceptance; integrations are not automatically enabled just because an upstream binary exists. Hardware-specific printer start, extra manufacturer-specific toolchanger commands and full physical interoperability remain separately validated.

## Post-v1 exploration — optional hardware tag reader

Explore an ESP32-based NFC/RFID companion using common reader hardware, resolving existing Maker Tags over the LAN. Device enrolment, least-privilege authentication and revocation must precede reader-initiated changes. Consider an enclosure/reference build and Home Assistant interoperability without making dedicated hardware compulsory.

Phone QR/NFC workflows and USB/OTG readers remain valid ways to use Maker Tags. The hardware companion is exploratory work after v1, not an active pre-v1 dependency.

## Release discipline

- Keep main deployable and use short-lived reviewed branches.
- Run applicable backend/frontend, migration, security, Docker and documentation checks before merging.
- Update affected user documentation and validation records with behaviour changes.
- Remove branches after confirming their work is merged, including content-equivalent squash merges.
- Keep genuine validation and implementation TODOs open; repository cleanup does not mean declaring untested features complete.
