# Recovering the reviewed PrusaSlicer 2.9.7 runtime (issue #221)

The missing file is a **MakerVault-created, reviewed runtime archive**,
not upstream PrusaSlicer source. The source can be retrieved separately,
but rebuilding it would produce a *new* binary identity that must be reviewed
and tested; do not relabel it with the old hash or release tag.

## Exact original release (preferred)

The original reviewed release was `prusa-runtime-v2.9.7-450d70d`, with the
single asset `prusa-2.9.7-headless-linux-amd64.tar.gz`:

- Exact archive size: **96094489 bytes**
- Exact archive SHA-256: `963eb81fd972d50c5f8fe54c3adb6dce2eab39c9ab223534b917eae76973d913`
- Original executable SHA-256: `4488d5b6ed97c818c4c19bef58b51704726e7a20407a8eda986bc88b3b13aa18`

Check host backups, any machine that originally prepared the reviewed
archive, and locally downloaded GitHub release assets. An existing
`slicer_engines` installation commonly contains the **unpacked** binary
and resources, not the original compressed archive; it cannot be
assumed to reproduce the byte-identical `.tar.gz`.

Example on Linux (adjust directory to the actual backup path):

```sh
find /path/to/backups -type f -name 'prusa-2.9.7-headless-linux-amd64.tar.gz' -print
sha256sum /path/to/recovered/prusa-2.9.7-headless-linux-amd64.tar.gz
stat -c '%s' /path/to/recovered/prusa-2.9.7-headless-linux-amd64.tar.gz
```

If and only if the recovered file matches both size and SHA-256:

1. As a repository maintainer, upload the **unchanged original archive** to
   a temporary GitHub release, for example `prusa-runtime-recovery-staging`.
   Do not extract/recompress, rename the inner folder or substitute an
   upstream AppImage.
2. On **main**, run the manually dispatched
   **Restore exact reviewed PrusaSlicer 2.9.7 release** workflow with
   `source_release_tag=prusa-runtime-recovery-staging`.
3. This workflow rechecks the pinned archive identity, safely unpacks it,
   checks every manifest file and the binary digest, restores the expected
   permanent release tag, and downloads the released asset again to verify.
4. Run **PrusaSlicer reviewed bundle + isolated worker acceptance** from
   GitHub Actions using `workflow_dispatch`. Require success through native
   installer, worker, positive-extrusion and combined-feature acceptance
   before closing issue #221.
5. Independently test the normal UI's install, upgrade/switch, rollback and
   uninstall operations, and update the issue's acceptance checklist.

Do **not** close issue #221 merely because the recovery workflow itself
exists. The restoration has not occurred until the permanent release asset
is visible and its install and native CI checks pass.

## No byte-identical archive exists

The existing pinned release cannot be restored from the source checkout or
an installed executable alone. The alternative is to package a **new
reviewed runtime** from a trusted upstream/runtime build with a **new
release tag and new SHA-256 pins**. That requires independently checking the
binary, profiles, executable dependencies and source provenance, then
rerunning all pinned native acceptance and installer/update/rollback tests.
Do not overwrite the old immutable `2.9.7/450d70d` identity.

The ordinary worker contract and other slicer CI checks can remain active
while recovery is outstanding. A successful worker-only run is not evidence
that the broken native installer URL has been repaired.
