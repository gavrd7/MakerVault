# Anycubic community Linux release policy

MakerVault prefers Anycubic's official indexed DEB. When the publisher's APT index is unavailable, MakerVault can discover the stable AMD64 AppImages from MineTech13 and develonrails, newest numeric application version first. Community results are independent origins, not publisher-authenticated packages.

## Reviewed versions and update policy

The installer exposes **only source, version, SHA-256 and byte-size combinations reviewed in** `slicer_worker/anycubic_community_policy.py`. Its fixed GitHub discovery cannot approve future versions or changed assets. GitHub release digests are corroboration, not a trusted approval source; an operator must inspect and approve a new exact version before it can enter the list. The initial approved archives include MineTech13 2.0.0.7 and both independently matching native 2.0.0.5 distributions. The 2.0.0.5 native payload comparison found 2,374 matching files with no changes across the two maintainers. The community executable is not claimed to have a publisher signature.

A separate community release remains selectable even when an official release exists. If a user-selected official DEB is unavailable, its installer may substitute only a reviewed community archive with **the same application version**; no silent downgrade, no overwrite of an installed version, and no automatic switch away from an active engine. Later community versions require explicit new digest reviews and native qualification. The version picker labels each source separately.

## Installation and worker safety

The installer downloads only the fixed HTTPS release asset, verifies its full expected archive SHA-256 and size, and statically extracts SquashFS using bounded system tools. It does not execute the AppImage runtime or third-party AppRun. It copies only the native bin/lib/resources tree, verifies every staged file, and writes its own controlled launch wrapper. It also applies the established worker-readable permissions before finalizing the immutable native file manifest. The worker independently rehashes native ELF, libraries, printer profiles, artwork resources and associated source records. Other engines and installed versions are preserved.

A successful CLI `--help` qualifies **startup only**. Each separate STL, multi-material, paint, support, modifier, prime tower, flushing, and combination capability requires exact-native G-code/effect evidence. Research CI writes an explicit, source-bound **review-only** evidence artifact. An operator must inspect and promote it explicitly through the existing privileged native-suite promotion process; the installer, web API and tests cannot self-authorize advanced features. Stock directional flushing, >4-tool crash cases, and unverified combinations remain restricted. Physical ACE/printer validation remains issue #37.

Native profile and artwork discovery is read-only from the installed, identity-verified resource bundle. Artwork lookup is independent of slicing; missing artwork falls back to MakerVault's existing procedural plate. The separate Elegoo PR #236 is unaffected.

## External security boundaries

AppImage packaging is not sandboxing. Runtime subprocesses retain the installer/worker's existing isolation policy, with no Docker socket or MakerVault database credentials. A future release cannot inherit an earlier archive digest, installed native manifest or qualified feature report. Community vendor impersonation or publisher authentication is never asserted.

## Native prime-tower / variable-layer limitation

The reviewed Anycubic 2.0.0.7 CLI successfully slices two independently
painted objects with distinct variable-layer schedules **when the user
explicitly disables the prime tower**. With the tower enabled, it rejects
that same plate during native validation (exit 205). MakerVault must not
silently change the user's prime-tower setting or imply the requested
purge exists. The backend now gives an actionable error, offering matching
layer schedules or an explicit tower-off choice. This is scoped to the
reviewed 2.0.0.7 behaviour; future binaries require new actual G-code
proof rather than inherited permission.

The Orca-family upstream has separately investigated prime-tower
compatibility with object layer schedules; see
[OrcaSlicer #11648](https://github.com/OrcaSlicer/OrcaSlicer/issues/11648)
and [#16938](https://github.com/OrcaSlicer/OrcaSlicer/issues/16938).
Those upstream fixes must not be assumed present in Anycubic's repackaged ELF.
