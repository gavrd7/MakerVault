# MakerVault v1.7.6 — Resilient engine management and print submission

This maintenance release improves the reliability of the shared six-engine slicer environment, profile discovery and native printer submission.

## Engine installation and management

- Persistent verified release metadata, independent provider recovery and automatic rate-limit backoff keep the engine manager usable during temporary upstream failures.
- Administrators may optionally configure a GitHub token in Settings or the engine manager. The deployment environment variable `MAKERVAULT_GITHUB_TOKEN` takes precedence. The saved GUI token is encrypted; its value is not returned by the API. Anonymous operation remains supported.
- Longer bounded extraction and runtime checks accommodate large AppImages. Compatible historical releases remain available for explicit selection and rollback.
- PrusaSlicer uses the publisher's signed Flathub/OSTree application and matching runtime. Private D-Bus setup, installer identity, serialized operations and private cache cleanup support install, removal and reinstallation without affecting other engines.
- The application preserves its build-time worker image approval when a local Compose tag overrides the runtime image reference.

## Native slicing and profiles

The common native adapters accept compatible installed releases rather than relying on fixed historical feature-version lists. OrcaSlicer 2.5.3 supports the shared multi-model plate transport. Exact installed binary identity, source profile versions, material and geometry constraints, and applicable native output audits remain required. An alternate release can use an existing contract without automatically inheriting historical verified feature status.

Official printer, process and filament search hides internal parent presets while preserving native inheritance. Filament search prefills the selected printer model; the filter is editable and can be cleared. Generic searches real upstream presets.

## Printer submission

Secure request identifiers now work on ordinary LAN HTTP origins as well as HTTPS. Submission setup errors are handled without leaving the modal stuck in its busy state. Explicit confirmation, duplicate-dispatch protection and live telemetry verification remain unchanged. HTTPS remains recommended for protecting credentials and network traffic.

## Upgrade

Follow the [standard update procedure](guide/administration/updates.md). Back up database, application data, encryption keys and persistent engine storage. Use the matching application and combined slicer images published for 1.7.6. Preserve existing volumes, engine-store permissions, credentials and internal service aliases. No engine reinstallation or GitHub token is required solely to upgrade.

After startup, verify application and worker health, installed engine inventory, release discovery and an appropriate test slice. Check native profile search and, only with an idle compatible printer and no unresolved submission, a small upload and verified print start.

## Validation and limits

[PR #230](https://github.com/gavrd7/MakerVault/pull/230) passed 13/13 automated checks at implementation commit `b6aee5a`, including the restricted-container signed Prusa installation lifecycle and native engine regression checks. Maintainer staging confirmed installation of PrusaSlicer 2.9.7 against existing storage, OrcaSlicer 2.5.3 multi-model K1 slicing, internal parent filtering, automatic filament model filtering and K1 print submission over HTTP. The later protocol and capability changes have automated validation; this is not exhaustive physical or exact-release qualification for every supported engine.

The release tag and paired container images are published by the maintainer after merging and final release-preparation checks.
