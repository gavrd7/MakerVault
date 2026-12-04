# Slicer licensing and attribution audit

Status: draft audit; not a declaration of licence compliance. Independent of installer hotfix PR #230.

## Scope

Review OrcaSlicer, Creality Print, Bambu Studio, PrusaSlicer, Snapmaker Orca, ElegooSlicer, UltiMaker Cura and Anycubic Slicer Next. Include upstream contributors, inherited fork notices, logos, bundled fonts, profile data, runtime dependencies, and software distribution. Distinguish integrated engines from planned integrations and identify the exact upstream revision and applicable licence for each distributed asset.

## Required changes before merge

- [ ] Inspect licence and copyright files at exact upstream tags/commits, including inherited notices and any asset-specific terms. Record verified evidence, not assumptions based on fork ancestry.
- [ ] Add a dedicated slicer acknowledgements section to the in-app About page, with upstream names, source and licence links and contributor credits; distinguish installed/downloadable engines from planned integrations.
- [ ] Add upstream acknowledgements to README and expand THIRD_PARTY_NOTICES.md to cover all engines, artwork and profile sources. Preserve MakerVault's own AGPL licence and distinguish third-party terms.
- [ ] Audit both current and historic MakerVault-distributed Orca binaries (including 2.5.0 and 2.5.3), GHCR layers, release assets and build workflows. Establish exact corresponding source, modifications, build/install scripts, notices and durable source availability for each distributed version; remediate gaps.
- [ ] Check the distinction between upstream-direct downloads and MakerVault redistribution, including copied/extracted runtimes and any bundled third-party components. Include applicable full licence texts and notices where required.
- [ ] Review logo provenance and trademark usage, including assets embedded by the frontend build. No endorsement implied.
- [ ] Update documentation and release checklist so new engines and versions retain required source references and notices; coordinate with the separate docs repository.
- [ ] Verify About links, packaged notices, source/build correspondence and CI. Record unresolved questions for maintainer review before merging.

## Initial findings

The existing About page focuses on media attribution. The third-party notices mention the Orca printer catalogue and Orca/Creality logos, but do not comprehensively document the independently developed slicer engines or MakerVault-distributed modified binaries. Acknowledgements alone do not establish compliance with applicable redistribution and corresponding-source obligations.

Do not alter the installer hotfix or merge this audit-only draft until the evidence and implementation above are complete.
