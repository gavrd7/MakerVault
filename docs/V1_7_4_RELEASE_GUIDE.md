# MakerVault v1.7.4 — Release and upgrade guide

> **Release preparation:** This document describes the planned v1.7.4 release. Merge the preparation PR and pass its CI **before** tagging or publishing the paired GHCR images. This document does not mean v1.7.4 is already published.

## Changes since v1.7.3

The changes below are the six pull requests merged to `main` after the `v1.7.3` tag:

| PR | Release change | Important compatibility boundary |
| --- | --- | --- |
| [#219](https://github.com/gavrd7/MakerVault/pull/219) | Example Compose slicer service renamed to `makervault-slicer` to match its container/image name | The `slicer-worker` DNS alias remains; existing operators do **not** have to rename their custom Compose service. Keep existing volumes, tokens and engine store |
| [#218](https://github.com/gavrd7/MakerVault/pull/218) | Snapmaker Orca integrated with the existing engine manager, native profiles, U1-focused software qualification and common slicer tools | Native/offline software checks are not a physical U1 print or toolchange qualification; version-specific feature gates still apply |
| [#220](https://github.com/gavrd7/MakerVault/pull/220) | Elegoo Slicer integrated through the shared workbench, version management and native profile catalogue, including tested Centauri Carbon 2/CANVAS software paths | 1.5.3.5 is a verified test target, not a mandatory pinned version; certain combined painting, modifiers, tower and transform cases remain conditional; physical CANVAS operation is not verified |
| [#224](https://github.com/gavrd7/MakerVault/pull/224) | Manual, checksum-gated workflow for publishing the reviewed MakerVault OrcaSlicer 2.5.3 AppImage | This is **an engine binary release** separate from the MakerVault app/worker `v1.7.4` tag. The approved asset is already published under `orcaslicer-2.5.3-mv1` |
| [#223](https://github.com/gavrd7/MakerVault/pull/223) | New PrusaSlicer installation path uses unmodified upstream Prusa/Flathub OSTree application and matching GNOME runtime | Publisher-signature verification; no rebuilt/repackaged Prusa binary and no automatic replacement of existing installations. Previously verified native feature restrictions still apply |
| [#222](https://github.com/gavrd7/MakerVault/pull/222) | Reviewed OrcaSlicer 2.5.3 compatibility binary **alongside 2.5.0**; exact-release profile discovery, installer hostname repair, automatic version/capability/profile refresh, known-printer model preselection, faster catalogue opening, and cross-engine **Generic** filament filtering | Retains the 2.5.0 rollback path; Generic is a search filter, not an invented manufacturer or replacement for each profile's upstream provenance. The approved 2.5.3 binary has the immutable SHA-256 below |

### Reviewed OrcaSlicer 2.5.3

- Published [MakerVault OrcaSlicer 2.5.3 asset](https://github.com/gavrd7/MakerVault/releases/tag/orcaslicer-2.5.3-mv1): `OrcaSlicer_Linux_V2.5.3_MakerVault.AppImage`, SHA-256 `ca5d61cafa9a640856797b35235ec774e2c6c03493de8e2ec48a4c28ee83d38b`.
- Its source maps to upstream OrcaSlicer commit `40c05129f566f3aef354ef4f9a6b3761fc678365`, plus the reviewed native compatibility change. Do not substitute an unreviewed upstream binary.
- Maintainer staging acceptance on 2 December 2026 passed all eight targeted checks: version-specific catalogue loading, K2 model preselection, Generic filament discovery/import, printer/PLA/0.20 mm process imports, 2.5.3 → 2.5.0 rollback, 2.5.0 → 2.5.3 reactivation, a second engine's shared profile UI, and a final K2 G-code slice.
- Offline G-code acceptance does **not** certify physical printing or every combined colour/support/seam/fuzzy/variable-layer/modifier scenario. Per-engine and per-version native guardrails remain active.

## Upgrading from v1.7.3

1. **Back up** the database, media, keys, custom `.env`, Compose configuration and slicer engine-store contents. Retain the same persistent named volumes or bind mounts.
2. **Do not assume published images exist before the release.** After v1.7.4 has been tagged and the release workflow has published both images, pull the version-matched `ghcr.io/gavrd7/makervault:1.7.4` and `ghcr.io/gavrd7/makervault-slicer:1.7.4` through the existing single Compose deployment.
3. For the supplied example, the Compose service is `makervault-slicer`, with alias `slicer-worker`. **Existing custom service names need not change.** If voluntarily adopting the example rename, reconcile the old container name without deleting the `makervault_slicer_engines` volume. Do not use `docker compose down -v`.
4. Keep worker/installer tokens and image-identity checks consistent. Confirm `sudo docker compose config --quiet` and that the application, slicer, database and Redis containers are healthy. If custom `SLICER_ENGINE_STORAGE` is set, verify it still points at the same store.
5. In **Slicer → View engine installations**, inspect engine/version status before installing or switching any native binary. Engine installations are explicitly requested; updating the MakerVault application/worker does not automatically change all native slicers.
6. Verify official profiles use the **active installed engine version**. With a known printer selected, the catalogue suggests its real native manufacturer/model; verify nozzle and native machine compatibility before importing. `Generic` searches native presets across upstream catalogues and preserves publisher/vendor provenance.
7. Perform one small offline native slice and inspect G-code/tool assignments before an optional physical print. For multi-material or third-party printers, verify physical material routing and firmware independently.

## Release gate (maintainer)

- [ ] Merge the v1.7.4 release-preparation PR and verify backend, frontend, worker, Docker and release-image contract checks on the final revision.
- [ ] Confirm the release tag matches `backend/makervault/version.py` and `frontend/package.json` exactly.
- [ ] Push `v1.7.4` only when ready to publish; verify the single tag-triggered workflow publishes the **paired** slicer image first and the application image with the matching immutable worker digest.
- [ ] Verify image availability, configuration/startup, migrations, UI version, native engine manager, and retained profile/engine-store data on staging before production deployment.
- [ ] Publish the GitHub release notes from the [v1.7.4 changelog](../CHANGELOG.md) and this guide. Neither this PR nor this guide creates/publishes the release.

Physical Snapmaker U1, Elegoo CANVAS and other printer-specific acknowledgements remain subject to [hardware-validation issue #37](https://github.com/gavrd7/MakerVault/issues/37). Native slicer feature guards remain documented in the [slicer guide](guide/3d-printing/slicer.md).
