# Slicer release — source and redistribution checks

Use this checklist for each new engine or engine version, **including old versions remaining downloadable or embedded in a published image**. This is an operational release gate, not a claim that prior releases have passed it.

## Identify what MakerVault distributes

- [ ] Record engine name, exact upstream tag **and commit**, source repository, application version, OS/architecture, binary URL and published SHA-256.
- [ ] Record whether the user downloads a publisher's unmodified release on demand or MakerVault **redistributes** a binary, extracted runtime, container layer, native profile bundle, logo or font.
- [ ] For publisher-direct installs, verify the official release metadata and signatures/checksums. Do not treat a user-requested download as the same distribution channel as a MakerVault-owned release.
- [ ] For MakerVault-distributed binaries, record all modifications and the exact source revisions, patches, build/install scripts, required compiler/dependency options and binary hashes.

## Corresponding source and notices

- [ ] Inventory the **actual shipped binary** and image contents, not only the build dependencies. Identify statically linked code where applicable, dynamically linked shipped libraries and bundled resource files.
- [ ] Check each bundled component's actual version, copyright licence and source identity against the build log and upstream source. Do not infer the effective FFmpeg licence or source version from the filename or a source-tree recipe alone.
- [ ] Supply complete corresponding source, required non-system dependencies and build/install information for each redistributed executable, observing each applicable licence (including copyleft and LGPL requirements).
- [ ] Publish source and licence/notice texts at an unauthenticated **durable** URL; record the source-archive digest and download evidence. Expiring CI artifacts are not a substitute.
- [ ] Ensure binary release assets, Docker image descriptions and user documentation point to the correct version-matched source and notices; preserve access for older distributed versions.
- [ ] Record upstream profile, logo, font and build-plate image provenance and terms. An exact Git blob match establishes origin but does not itself grant trademark permission.
- [ ] Confirm MakerVault's own licence is still correctly distinguished from independently developed engines and their bundled assets.

## Validation and approval

- [ ] Run the source review, exact-binary dependency audit, packaged-notices check, full app tests, slicer worker contract and supported native binary smoke tests.
- [ ] Check both source and binary SHA-256 values after download. Preserve reproducibility notes without promising a bit-for-bit reproduction unless demonstrated.
- [ ] Record maintainer review of all exceptions, copyright/notice obligations and outstanding legal questions.
- [ ] Publish the approved source archives through the controlled source-only workflow; confirm public retrieval and version-specific links before announcing release completion.
- [ ] Update the [in-app acknowledgements](../../frontend/src/components/AboutPage.jsx), [third-party notices](../../THIRD_PARTY_NOTICES.md), [engine guide](slicer-engine-installer.md) and the [separate user guide](https://github.com/gavrd7/MakerVault-docs).

## PR merge versus source-publication gates

The licensing/attribution code and source-publication workflow can be reviewed and merged into `main` **before** the source-only GitHub release is created, because the publication job intentionally runs only from `main`. Merging the code is **not** an assertion that all outstanding historical corresponding-source obligations or trademark permissions have been satisfied.

**Before merging this PR:** confirm that the last head has successful licence packaging tests (including archive notice unit tests), successful source-review CI for both versioned archives, binary inventory checks, worker and application checks, and no conflicts. Confirm the acknowledgements are accurately scoped to upstream projects without endorsement claims. Inspect the exact original-binary and source-review identity records; do not describe the review archives as complete source merely because those checks pass.

**Before declaring either previously distributed Orca binary fully source-compliant or announcing source publication as complete:** reconcile statically included code and required build/install sources for each historical binary; review any outstanding artwork rights and notices; obtain explicit maintainer approval; then run the controlled `main` source review and source-only publication with the public review record. Confirm unauthenticated downloads and hashes, link the release from every relevant distribution channel, and retain the archives for old versions. If review reveals a gap, improve the source archive rather than altering or silently replacing any installed binary.

This separation keeps the merge workflow technically achievable without misrepresenting a candidate archive as complete Corresponding Source. The publication requirements above remain mandatory for the corresponding distribution obligations, whether or not this PR's credits and tooling have already merged.

## Current reviewed Orca references

- [Exact source and build revisions](orca-corresponding-source.md)
- [Shipped-binary dependency evidence](orca-distributed-binary-audit.md)
- [Licensing audit and unresolved checks](slicer-licensing-audit.md)
- [Source archive review workflow](../../.github/workflows/orca-source-review.yml)
- [Binary dependency inventory workflow](../../.github/workflows/orca-binary-dependency-audit.yml)
- [Controlled source publication workflow](../../.github/workflows/orca-source-publish.yml)

**Do not certify an incomplete archive as Corresponding Source solely because its review CI passed.** A reviewer must establish that the required source and notices match the released binary.
