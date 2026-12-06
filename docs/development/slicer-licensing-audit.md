# Slicer licensing and attribution audit

Status: implementation and evidence review in progress; not a declaration of licence compliance. Independent of installer hotfix PR #230.

## Scope

Review OrcaSlicer, Creality Print, Bambu Studio, PrusaSlicer, Snapmaker Orca, ElegooSlicer, UltiMaker Cura and Anycubic Slicer Next. Include upstream contributors, inherited fork notices, logos, bundled fonts, profile data, runtime dependencies, and software distribution. Distinguish integrated engines from planned integrations and identify the exact upstream revision and applicable licence for each distributed asset.

## Required changes before merge

- [ ] Inspect licence and copyright files at exact upstream tags/commits, including inherited notices and any asset-specific terms. Record verified evidence, not assumptions based on fork ancestry.
- [x] Add a dedicated slicer acknowledgements section to the in-app About page, with upstream names, source and licence links and contributor credits; distinguish installed/downloadable engines from planned integrations.
- [x] Add upstream acknowledgements to README and expand THIRD_PARTY_NOTICES.md to cover all engines, artwork and profile sources. Preserve MakerVault's own AGPL licence and distinguish third-party terms.
- [ ] Audit both current and historic MakerVault-distributed Orca binaries (including 2.5.0 and 2.5.3), GHCR layers, release assets and build workflows. Establish exact corresponding source, modifications, build/install scripts, notices and durable source availability for each distributed version; remediate gaps.
- [ ] Check the distinction between upstream-direct downloads and MakerVault redistribution, including copied/extracted runtimes and any bundled third-party components. Include applicable full licence texts and notices where required.
- [x] Review logo provenance and trademark usage, including assets embedded by the frontend build. No endorsement implied. (Upstream artwork byte matching and non-endorsement notices are documented; review of any additional asset-specific permissions remains an independent open gate below.)
- [x] Update documentation and release checklist so new engines and versions retain required source references and notices; coordinate with the separate docs repository. ([Release checklist](slicer-redistribution-release-checklist.md); [companion user-guide PR #46](https://github.com/gavrd7/MakerVault-docs/pull/46) — pending merge.)
- [ ] Verify About links, packaged notices, source/build correspondence and CI. Record unresolved questions for maintainer review before merging.

## Release acceptance gate

For each redistributed engine/version, record the binary digest, exact upstream revision, local modifications, complete corresponding source (including required non-system dependencies and build/install scripts), applicable notices, and durable public download URL. Verify that the source is downloadable without authentication and that the archive checksum matches. Retain source for historic distributed binaries and inherited container layers. CI success alone does not satisfy this gate. Upstream-direct installation is not evidence that a MakerVault-published image contains no redistributed engine.

## Implementation evidence

- About acknowledgements, README, and third-party notices are present; direct licence links are implemented. Asset-specific evidence and link validation remain to be checked.
- The main, generic worker and standalone bundle Dockerfiles package additional notices; validate the resulting images.
- The two reviewed Orca binary digests and exact build revisions are documented in [Orca source information](orca-corresponding-source.md). The source-review workflow reconstructs both patched trees without rebuilding the binaries and produces checksummed review archives. The new source archives also contain checksum-verified FFmpeg n7.0.3 and CPython 3.12.13 source candidates. These expiring CI artifacts are not durable corresponding-source distribution. A controlled source publication workflow exists, but no durable complete-source archive has been published yet. Do not mark the source gate complete until this is independently verified.

## Implementation handoff

The separate [MakerVault-docs PR #46](https://github.com/gavrd7/MakerVault-docs/pull/46) contains current-tense slicer upstream attribution for the user guide. The [evergreen slicer redistribution release checklist](slicer-redistribution-release-checklist.md) requires exact identity, binary-content review, dependency-source availability, appropriate copyright notices and durable source links for future releases. Neither action clears the pending historic source-distribution obligations.

The exact Orca source review with included FFmpeg/CPython source archives [passed for both versions](https://github.com/gavrd7/MakerVault/actions/runs/47443002030). The source review is a positive verification of the two referenced tarball checksums only, not complete correspondence for the shipped payloads.

## Verified upstream licence evidence

The following root licence files were retrieved and their text inspected. Blob identities permit subsequent verification; this establishes the project-level licence, not separate rights for every bundled resource.

| Project | Revision inspected | File | Git blob | Licence |
| --- | --- | --- | --- | --- |
| Orca 2.5.0 | 40ecc66f78ed72dc368e0c1ebe40d77f00cc8a19 | LICENSE.txt | dba13ed2ddf783ee8118c6a581dbf75305f816a3 | AGPL-3.0 |
| Orca 2.5.3 | 40c05129f566f3aef354ef4f9a6b3761fc678365 | LICENSE.txt | dba13ed2ddf783ee8118c6a581dbf75305f816a3 | AGPL-3.0 |
| Creality Print | 6262848e302b8c0d593f2b341cd01310aa2f58a1 | LICENSE.txt | f23ede7e4a57a42d4afea20c01b244991fa344a5 | AGPL-3.0 |
| Bambu Studio | 23a33758933e712c6041e1f8f135f7d6b50004aa | LICENSE | dba13ed2ddf783ee8118c6a581dbf75305f816a3 | AGPL-3.0 |
| PrusaSlicer | version_2.9.7 | LICENSE | 70eec1ee036bb3d375349df21457cb1d149731d5 | AGPL-3.0 |
| Snapmaker Orca | v2.4.1 | LICENSE.txt | dba13ed2ddf783ee8118c6a581dbf75305f816a3 | AGPL-3.0 |
| ElegooSlicer | 3f1042e9e44c4ad10a721d7c9432c8fe15205202 | LICENSE.txt | dba13ed2ddf783ee8118c6a581dbf75305f816a3 | AGPL-3.0 |
| Anycubic Slicer Next | 6103ed8b511609658d00d0538cc7f0609cdb57da | LICENSE.txt | dba13ed2ddf783ee8118c6a581dbf75305f816a3 | AGPL-3.0 |
| Cura | main (planned integration) | LICENSE | 07b1d92c0e9e07904bdf81c332b69a7df54bf127 | LGPL-3.0 |
| CuraEngine | main (planned integration) | LICENSE | dba13ed2ddf783ee8118c6a581dbf75305f816a3 | AGPL-3.0 |

The Elegoo SVG and Anycubic embedded PNG have been matched against exact upstream resources; see THIRD_PARTY_NOTICES.md for provenance and limitations. The corrected Orca source inventory workflow [passed for both versions](https://github.com/gavrd7/MakerVault/actions/runs/47436005220). Permanent publication and dependency coverage are still outstanding.

## Updated historical binary evidence (5 December 2026)

[CI run 47465277515](https://github.com/gavrd7/MakerVault/actions/runs/47465277515) identified **both** previously unmatched Orca 2.5.0 libraries by comparing their bytes against original archived Ubuntu binary packages: SQLite `3.45.1-1ubuntu2.9` and Expat `2.6.1-2ubuntu0.6`. Those exact source packages and their Ubuntu copyright notices are now inputs to the 2.5.0 source-review archive. Both versions' archives additionally include checksum-verified FFmpeg n7.0.3, CPython 3.12.13, and the shipped pip 25.0.1 source distribution.

The binary-provenance question is **resolved** for those two libraries. Final source-archive CI, remaining static/linkage provenance, asset-specific notices/rights, durable public publication and checksum/access verification are **separate** gates. Keep those distinctions when updating this checklist; do not repeatedly mark the historical libraries as unknown.

The [bundled artwork and typeface review](slicer-artwork-licence-review.md) now enumerates the exact five checked-in engine marks, K1/K2 plate artwork, and four font assets with provenance, notice packaging and non-endorsement constraints. It records a neutral-label fallback for marks whose independent rights cannot be cleared. This completes the *technical asset inventory* but not an independent trademark rights determination.

## Current review and merge gate

The About page, README and third-party notices now acknowledge the independent slicer engines. Local SVG/PNG provenance has been established, but those byte comparisons do not provide trademark permissions or establish asset-specific redistribution rights. Preserve any applicable upstream artwork notices.

The source-review CI produces both patched Orca source trees, the original build recipes and an inventory of dependency URLs and notices. This is **not** proof that all bundled non-system dependency sources and corresponding notices are durably available. The modified 2.5.0 AppImage in the pinned GHCR image, its extracted runtime, and the published 2.5.3 AppImage need binary-specific dependency and notice inventories reconciled against their source revisions.

### Evidence required before approval

- [ ] Audit the exact contents of both distributed AppImages and the inherited 2.5.0 container layer: list shipped libraries and other non-system components, their source revisions, copyright notices and applicable licences.

  Initial extracted-payload inventories and concrete dependency gaps are now recorded in [the distributed binary audit](orca-distributed-binary-audit.md), with a second CI pass adding ELF linkage and packaged Python metadata; exact component source/notice correspondence remains open.
- [ ] Match every shipped non-system component requiring corresponding source to a durable public source download, with a verifiable identity and build/install instructions; record exceptions justified as system libraries.
- [x] Record the bundled artwork/font provenance, attribution and maintainer retention decision for descriptive product identification; see [artwork review](slicer-artwork-licence-review.md). Reassess any explicit restriction, rights-holder objection or different use; this is not an independent legal clearance.
- [ ] Execute the controlled source publication only after the above review, verify the public download and checksums for both versions, and link the immutable source assets from the corresponding binary release and runtime documentation.
- [ ] Confirm the final PR head's required checks pass, and confirm the source delivery remains available for historical published builds.

The source-publication workflow must not be treated as a licence-compliance certificate. No previously released binaries or container images are changed by this PR. Keep this PR in draft until the acceptance items above have evidence; do not merge merely because the CI is green.
