# Anycubic community Linux release policy

MakerVault prefers Anycubic's official indexed DEB. When the publisher's APT index is unavailable, MakerVault can discover the stable AMD64 AppImages from MineTech13 and develonrails, newest numeric application version first. Community results are independent origins, not publisher-authenticated packages.

## Reviewed versions and update policy

The installer exposes **only source, version, SHA-256 and byte-size combinations reviewed in** `slicer_worker/anycubic_community_policy.py`. Its fixed GitHub discovery cannot approve future versions or changed assets. GitHub release digests are corroboration, not a trusted approval source; an operator must inspect and approve a new exact version before it can enter the list. The initial approved archives include MineTech13 2.0.0.7 and both independently matching native 2.0.0.5 distributions. The 2.0.0.5 native payload comparison found 2,374 matching files with no changes across the two maintainers. The community executable is not claimed to have a publisher signature.

A separate community release remains selectable even when an official release exists. If a user-selected official DEB is unavailable, its installer may substitute only a reviewed community archive with **the same application version**; no silent downgrade, no overwrite of an installed version, and no automatic switch away from an active engine. Later community versions require explicit new digest reviews and native qualification. The version picker labels each source separately.

## Installation and worker safety

The installer downloads only the fixed HTTPS release asset, verifies its full expected archive SHA-256 and size, and statically extracts SquashFS using bounded system tools. It does not execute the AppImage runtime or third-party AppRun. It copies only the native bin/lib/resources tree, verifies every staged file, and writes its own controlled launch wrapper. It also applies the established worker-readable permissions before finalizing the immutable native file manifest. The worker independently rehashes native ELF, libraries, printer profiles, artwork resources and associated source records. Other engines and installed versions are preserved.

A successful CLI `--help` qualifies **startup only**. Each separate STL, multi-material, paint, support, modifier, prime tower, flushing, and combination capability requires exact-native G-code/effect evidence. Research CI writes a source-bound **review-only** evidence artifact. For the uniquely reviewed MineTech13 **2.0.0.7** ELF and 2,420-file candidate manifest, the specific passing and failing offline fixture outcomes from GitHub Actions run **47682936294**, artifact **16001763036**, were independently examined and committed as a fixed, auditable source-controlled policy in `anycubic_community_review.py`. Only an installation matching the exact reviewed archive, native ELF, raw file manifest and MakerVault launcher receives those pre-reviewed offline feature receipts. The ordinary installer cannot invent approvals for later versions, packages, or different sources, and an arbitrary successful startup never approves features. Any other source must use the privileged manual native-suite promotion process after its own review. Stock directional flushing and unverified combinations remain restricted; software-proved 5–16 logical materials are scoped to this exact binary, not to physical ACE support. Physical printer validation and submission remain issue #37.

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

## Distinguishing proven combinations from blanket combined parity

The native 2.0.0.7 diagnostic proves ten explicit **single-source model**
colour/semantic/variable-layer shapes and two independent two-material painted
modifier tests. MakerVault assigns those supported shapes separate evidence
categories: `semantic_paint_combinations`, `painted_positive_region`, and
`painted_negative_region`. Backend and worker derive admission from the
actual requested objects and source 3MF, respectively. They do **not** infer
general `combined_features` from these observations. Other multi-model,
multi-volume, different-layer/tower and arbitrary mixed-feature projects still
require their own native G-code test. The semantic-combination receipt is now activated **only** for the
previously audited exact MineTech13 2.0.0.7 native ELF following review of
Actions run 47693404721 / artifact 16006207274: all ten one-object
paint/semantic/layer checks passed and the broader multi-object combined suite
still failed. The paired painted positive/negative tests also passed. No
unverified arbitrary combination, stock flush or physical submission is
implicitly approved.
