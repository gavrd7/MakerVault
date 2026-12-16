# Future reviewed Orca compatibility releases

Add a JSON file named `<upstream-version>-mv<N>.json` and a reviewed unified diff in this directory **only when a real upstream version needs a custom build**. No placeholder release is enabled.

Required JSON keys:
- release: exact version-mvN matching the filename.
- upstream: full immutable upstream Git commit (verify against the intended upstream tag).
- patch: repository-relative patch path in this directory.
- patch_sha256: lowercase SHA-256 of the reviewed patch file.
- sources: explicit supplementary source inventory, each entry containing name, HTTPS url, sha256 and provenance. Include exact non-system shipped and linked dependencies not adequately captured in the build; verify runtime package identities, uv registry sources and notices where relevant.
- review_requirements: nonempty list recording version-specific source, notice, licence and relinking decisions to review after the build.

The patch policy currently admits only the existing cut-retraction schema correction from 18 to 30 mm, in the matching native configuration entry. If upstream fixes the problem, prefer its official binary instead. If the schema changes, review and update the policy; do not bypass it.

## Operator flow

1. Review the new upstream release and exact commit, patch and source inventory; merge the manifest PR. Never reuse an existing release ID for different bytes.
2. On main manually run **Build future reviewed Orca candidate**, selecting the manifest ID. The fresh build captures its patched source, submodules, dependency build source candidates, configure/link records, static archive hashes, actual AppImage payload hashes, tooling and native acceptance logs. No caches, publication or deployment.
3. Review the actual captured dependencies and runtime inventory against the manifest, licences and source obligations. Check other MakerVault feature compatibility and hardware where needed; the automated native K1/K2 single-tool and K2 two-tool tests are not blanket feature certification. Capture additional evidence or revise the manifest and rebuild if needed. The source bundle is a candidate, not legal certification or guaranteed offline build.
4. Record a public review and approve the exact binary and source SHA-256 values from the artifact. On main dispatch **Publish future reviewed Orca candidate** with the release ID, successful run ID, both hashes, review URL and explicit confirmation. It verifies the archive and run, creates a draft release, checks the uploaded assets and publishes them together under orcaslicer-<release>, not as the latest app release. Never overwrite a previous release. If draft verification fails, inspect the draft; no automatic replacement.
5. Separately qualify and register the exact binary URL/hash in MakerVault's existing engine catalogue as appropriate. The publication workflow does not change engine selection, install, rollback, production images or deployment.

Existing 2.5.0/2.5.3 binary and historical source workflows/releases remain unchanged. Expensive candidate builds and publication are manual-only. The lightweight contract tests run on relevant pull requests.

### 2.5.4-mv1 source supplement

Use the **Verify Orca 2.5.4 candidate source supplement** workflow before
publishing candidate run `49552136120`. It does not publish or build an engine.
The original AppImage and source archive stay unchanged. The supplement matches
the bundled Ubuntu runtime files against the exact package versions, captures
Ubuntu sources and notices (including the build's static libspnav input), and
pins uv's source, Cargo lock and binary-derived dependency evidence. The source
and the small review-evidence artifact are separate.

Review the evidence and the original build/link records together, including
static sources, notices and any relinking requirements. Passing this workflow
is not by itself a determination of complete corresponding source. The manual
publisher additionally requires `supplement_run_id` and `supplement_sha`
for 2.5.4-mv1 and checks that the supplement is bound to the same approved
binary and original source archive. Do not substitute a newer package or a
different candidate to silence a mismatch. Engine Manager registration remains
a separate change after publishing and verifying the actual release assets.
