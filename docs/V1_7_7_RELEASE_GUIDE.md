# MakerVault v1.7.7 — Anycubic Slicer Next integration

This release brings Anycubic Slicer Next into MakerVault's shared native slicer workbench. It is a **software-qualified offline integration**, not certification of physical Anycubic printers or ACE feeders.

## Engine distribution and installation

- Prefer the official publisher's Ubuntu DEB where an authentic, verified release is accessible.
- When the publisher's distribution is unavailable, present separately labelled **reviewed, pinned community AppImage** alternatives. Only exact sources and binary/resource digests that have been independently inspected and approved may be installed. A new upstream/community release is never approved automatically.
- Keep installed versions separately selectable. Do not silently downgrade, replace an already installed version, or overwrite another source's installation. Retain explicit update, activate, rollback and removal flows.
- Native executable, bundled shared libraries, profile resources and printer artwork are independently verified by the installer/worker; third-party AppRun scripts are not executed as installer hooks.

## Native slicing and shared interface

The adapter uses MakerVault's existing plate workspace, profile selector, painting and modifier controls, and native slicing worker. The reviewed **MineTech13 Anycubic Slicer Next 2.0.0.7** community binary completed exact-identity software diagnostics for ordinary single/multi-material G-code, selected colour/seam/support/fuzzy painting, variable layers, native positive/negative modifiers, independently audited painted-region cases and explicitly enumerated two-model combinations. Expanded 5–16 logical-material **offline** tests passed for the reviewed native executable. These results do not certify any specific physical feeder arrangement.

Native printer/process/filament profiles are discovered from the installed verified resources. The bed-artwork adapter uses native PNG textures and STL geometry where valid, with the shared MakerVault procedural bed fallback when artwork is missing or incompatible.

## Deliberate native compatibility restrictions

- The reviewed native 2.0.0.7 executable rejects **different per-object variable-layer schedules with prime tower enabled** (exit 205). Use matching schedules or explicitly disable the tower; MakerVault must never silently change the setting.
- Stock manual directional flushing requests are not reflected in native output; that path stays restricted. A separately audited alternate tower-purge route is available only for its bounded validated model/profile/volume shape and exact-binary receipt. Do not treat this as unrestricted manual flushing.
- Arbitrary combined painting, modifiers, supports, material assignment and tower scenarios are not implicitly approved by successful individual effects. MakerVault validates each admitted combination and preserves existing guards.
- Logical material tests do not establish physical **ACE** feeder routing, tool-to-slot mapping or reliable printer submission.

Restrictions apply to the actual tested executable and combination, not permanently to all future Anycubic versions. New versions must obtain fresh independent native effect evidence before their capabilities are enabled. Physical verification and print submission remain tracked in [issue #37](https://github.com/gavrd7/MakerVault/issues/37).

## Validation and provenance

For [PR #227](https://github.com/gavrd7/MakerVault/pull/227), the reviewed community native diagnostic passed real offline G-code tests, disposable-store production installer lifecycle, native printer-model discovery and native artwork inspection (15 textures and 15 bed geometries). The intentionally failed broad `combined_features` and stock `flush_volume_effect` cases remained disabled, with no physical submission approval. Pre-version-bump main CI, backend/frontend, worker contracts, native engine regressions and combined-container isolation all passed.

The official publisher's native acceptance workflow was intentionally skipped when the official DEB could not be retrieved. A verified community executable is **not** a publisher-authenticated executable. CI passing is also not real-printer testing. Run final CI against the version-bump head before merging or releasing.

## Upgrade and publishing

Follow the [standard update procedure](guide/administration/updates.md). Back up MakerVault's database, application files, encryption keys and persistent engine store. After merging, publish tag **v1.7.7** and matching application/combined slicer container images using the normal release workflow; this guide does not publish or build them.

Deploy the matching application and slicer-worker image pair, preserve persistent volumes and internal service aliases, and verify database/worker health, the installed-engine inventory, release catalogue, printer profiles and an ordinary offline test slice. Existing installed engines do not need reinstalling solely for the application version increment. Keep physical Anycubic print submission disabled until the dedicated hardware validation is completed.
