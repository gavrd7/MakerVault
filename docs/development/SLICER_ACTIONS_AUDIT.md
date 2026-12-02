# MakerVault slicer GitHub Actions audit

Audited 2 December 2026 as part of PR #223 (official PrusaSlicer Flathub migration).

## Production release path: retain

- `.github/workflows/publish-container.yml` is the **current** versioned release process. It publishes the MakerVault application and the combined `ghcr.io/gavrd7/makervault-slicer` image from the same release. Do not remove or replace this with an engine-specific publisher.
- `.github/workflows/ci.yml`, `slicer-contract.yml`, `slicer-combined-smoke.yml` and `guide.yml` protect core application, worker, isolation and documentation contracts.
- `orca-real-smoke.yml`, `orca-reviewed-compatibility.yml`, `native-modifier-orca.yml` and `native-modifier-creality.yml` protect distinct native features. **Orca remains the sole MakerVault-patched slicer binary**.
- `elegoo-native-smoke.yml` and `snapmaker-native-smoke.yml` cover those separate publisher runtimes.

## Official PrusaSlicer: replace obsolete custom release path

Removed on PR #223:

- `prusa-reviewed-runtime-smoke.yml` — downloaded the deleted custom Prusa release.
- `prusa-pinned-headless-candidate.yml` — compiled Prusa from pinned upstream source.
- `prusa-released-runtime-smoke.yml` — verified the defunct bespoke GitHub release.
- `publish-prusa-runtime.yml` — republished the deleted custom 2.9.7 archive.
- `publish-prusa-dynamic-runtime.yml` — compiled/published further custom Prusa archives.

Retained:

- `prusa-official-flatpak-probe.yml` — official GPG-verified Flathub release, version discovery, exact application and GNOME runtime, native slicer acceptance, installer UID10002, isolated worker UID10001, MMU/XL/INDX mixed-paint validation.
- `prusa-worker-contract.yml` — static independent Prusa worker integration tests.
- The official native workflow no longer contains six old `continue-on-error` diagnostic steps for host ELF, nested Flatpak, experimental GNOME loader import or disposable worker variants. Their failures were exploratory, not valid acceptance evidence. The **real staged publisher runtime and restricted worker slice** remains mandatory and fail-closed.
- `slicer_worker/prusa_runtime_install.py` and its archive tests — **historical verification logic only**; no new installation route should call this legacy unpacker. The engine registry still supports previously installed legacy binaries. Do not delete users' engine-store versions when retiring workflows.

## Bambu: pinned image is a test fixture, not a production pin

**Keep `bambu-real-binary.yml` for now.** It verifies an immutable, official Bambu Studio `02.09.01.70` AppImage. Its temporary image builds are **CI-only** and do not publish a Bambu-specific production container or force users to install that version. It tests native shape modifiers, composite negative volumes, multi-material/facet painting, genuine G-code and isolated combined-container behaviour. The fixed-version hash is intentional for a reproducible regression.

`bambu-dynamic-release-smoke.yml` separately verifies the newer official publisher build `02.09.02.62` and real G-code under the dynamic installer. It **does not** exercise the pinned suite's complete painting/modifier matrix.

Plan to retire the pinned Bambu candidate workflow only when these feature tests have been moved to a version-parameterised **official publisher binary** acceptance workflow and pass for the supported installer versions. At that point, retire unused `scripts/prepare_bambu_staging.py`, `Dockerfile.bambu-combined-candidate` and any other candidate-only fixtures **together**, after confirming they have no other consumers. Do not remove production registry's historical digest compatibility checks for already-installed versions.

## Old generic publisher: retired

`publish-generic-slicer-worker.yml` was a manual one-off publisher for `makervault-slicer:0.1.0`, pinned to an old repository snapshot. It is superseded by `publish-container.yml`, which builds the combined slicer as part of each versioned release. The one-off workflow has been removed.

## Manual Orca publisher: retain, review separately

`publish-orca-worker.yml` targets the historical reviewed `2.5.0-mv1` custom Orca bootstrap. The combined worker uses the existing verified Orca base digest, so deleting this workflow would lose historical build/recovery guidance for the one permitted custom engine. Its original GitHub Actions artifact may have expired and a newer MakerVault-specific Orca release/build channel may supersede it; **do not claim that its dispatch remains functional or retire it until the current Orca release process is confirmed**.

## Guardrails

- Publisher-distributed engines: no MakerVault source rebuilds or engine-specific production images.
- Publisher release selection must remain dynamic, using signed release evidence and per-version isolation.
- Existing installed engine versions retain their runtime identity and rollback compatibility.
- Remove obsolete jobs *and* their bespoke release publishers; never use an expired artifact to claim active CI coverage.
- The active MakerVault default-branch ruleset (ID `24078334`) was inspected on 2 December 2026. Its required status contexts are `backend`, `frontend`, and `docker` (integration ID `15368`), and **none** of the removed Prusa or old publisher workflows are required. If repository rules change later, verify these checks again: workflow removal alone cannot update branch protection.
