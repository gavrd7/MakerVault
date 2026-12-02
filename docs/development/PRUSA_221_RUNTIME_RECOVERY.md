# Issue #221: PrusaSlicer runtime should come from official Linux distribution

## Architecture decision

MakerVault's normal slicer engines use downloaded publisher-maintained binaries.
**OrcaSlicer is the sole MakerVault-specific binary exception**, currently
required for a known native compatibility workaround. PrusaSlicer must
not become a second bespoke MakerVault binary.

The deleted `prusa-runtime-v2.9.7-450d70d` asset was a separate
MakerVault-packaged headless Linux bundle from upstream source.
It was **not** the upstream source code, and restoring its deleted
release would only re-establish the old, undesirable distribution model.

The official PrusaSlicer project states that since 2.9.x, Linux binaries
are distributed via **Flathub**, not as Linux AppImages in GitHub releases.
PrusaSlicer 2.9.7 is the stable Flathub build `com.prusa3d.PrusaSlicer`.

Sources:
- https://github.com/prusa3d/PrusaSlicer
- https://flathub.org/apps/com.prusa3d.PrusaSlicer
- https://github.com/flathub/com.prusa3d.PrusaSlicer

## Why the GitHub ZIP and source archive are not a Linux alternative

Prusa's official [2.9.7 GitHub release](https://github.com/prusa3d/PrusaSlicer/releases/tag/version_2.9.7)
does publish a `PrusaSlicer-2.9.7.zip`, but this is the **Windows portable
application**, not a Linux x86_64 runtime. The automatically generated
GitHub source ZIP/tar.gz archives contain source code rather than an
executable. The official PrusaSlicer README explicitly directs Linux
users to Flathub and Windows/macOS users to GitHub releases:
https://github.com/prusa3d/PrusaSlicer

Do not download the Windows portable ZIP or source archive into the Linux
installer, rename them to `.AppImage`, or execute them through Wine.
That would fail native CLI and worker acceptance and would violate the
upstream binary architecture.

## Proposed implementation (requires native qualification)

Use the official upstream-approved Flathub app and its runtime dependencies,
without rebuilding or repackaging its slicer binary. The container-bound
install/upgrade and worker model must be adapted carefully:

1. Resolve the `com.prusa3d.PrusaSlicer` x86_64 stable ref through a
   GPG-verified Flathub repository and record its immutable OSTree commit,
   reported app version, source repository and runtime dependencies.
2. Create a private, versioned installation in MakerVault's engine-store
   without requiring root writes at slicing time. Decide whether an
   installation-only Flatpak invocation can export a trustworthy, read-only
   runtime for the existing worker; **do not assume a Flatpak launcher
   is interchangeable with a normal AppImage or executable**.
3. Validate `flatpak run com.prusa3d.PrusaSlicer --help` and
   `--export-gcode` on native test meshes with actual positive extrusion.
   Test native 3MF painting and process settings, including the existing
   Prusa parity fixtures, before enabling this as a production engine.
4. Ensure network, sandbox, FUSE, UID 10001/10002, read-only mounts, model
   transfer and output directory requirements are satisfied with no relaxed
   worker privileges. The worker itself must remain network-isolated.
5. Integrate installation, update, version switch, rollback and uninstall
   into the **existing** MakerVault installer UI and signed engine-store
   identity. Dynamic published versions must not be replaced with a single
   hardcoded binary version.
6. Preserve existing installed reviewed Prusa 2.9.7 engines through
   migration until the official runtime is proven; never silently switch
   users to an unverified runtime.
7. Replace the missing-release installer catalogue and native CI references
   only after the official runtime's actual CLI and worker acceptance pass.

The legacy archive's SHA-256 and binary hash remain historical evidence,
but are **not** valid pins for a Flatpak download or its OSTree commit.

## Verified official Flatpak evidence (2 December 2026)

- Flathub stable `com.prusa3d.PrusaSlicer` installed on a clean Ubuntu 24.04
  GitHub-hosted runner without compiling upstream source.
- The native publisher package identified itself as
  `PrusaSlicer-2.9.7+flathub.org`, with Flathub app OSTree commit
  `22caa5995fef8170cbed1d404f993996e5552e47159391666a7b096a85d8f641`.
  This is the observed installed commit, **not** a globally approved,
  immutable installation pin for future published releases.
- The official `prusa-slicer --help` advertised `--export-gcode`.
- A real binary STL 20 mm cube sliced through `flatpak run` and produced
  a G-code file containing 3,546 moves with extrusion words in the initial
  native probe (successful workflow run 46810487347). The new, stricter
  positive-E auditor is being qualified separately.
- This does **not** yet show equivalence to the existing reviewed MMU, XL,
  painting and printer-specific features, nor compatibility with the
  production read-only network-isolated worker UID.

Subsequent native CI also passed:
- With Flatpak network access disabled, MakerVault's strict positive-E
  G-code auditor counted **3,157 positive XY extrusion moves**.
- The official Flathub application includes
  `share/PrusaSlicer/profiles/PrusaResearch.ini` with SHA-256
  `a6155d92471d3b0ae11bed051bb04a4c1157fd6b05fef22416eafd12bce9c839`,
  matching the existing reviewed MakerVault vendor-profile digest exactly.
- MakerVault's existing printer, filament and print preset inheritance/flat
  INI importer accepted the publisher bundle without changes.
- The unchanged native Prusa CLI accepted all three individually flattened
  MakerVault profiles and deposited **3,737** audited positive-E XY moves.

The initial nested-Flatpak Docker launch was blocked by Flatpak's
session-service and namespace requirements. These were **not** resolved by
mounting its local user-store or adding a private D-Bus session.

A later GitHub Actions native pass did find a genuinely compatible path:
run the publisher's original PrusaSlicer ELF with its matching GNOME 50
publisher runtime **dynamic loader** in MakerVault's existing generic
worker container, without invoking the Flatpak sandbox itself. This passed
with UID 10001, no network, dropped capabilities, a read-only container
filesystem and 3,737 real positive-E XY extrusion moves. The same route
also passed a version-staged runtime with recorded publisher app/OSTree
identity (run 46837675933). Neither application nor GNOME runtime was
rebuilt, patched or replaced by a MakerVault binary.

The PR now contains `prusa_flatpak_distribution.py` for official signed
Flathub discovery and installation metadata; `prusa_flatpak_staging.py`
for private version-scoped publisher file publication; the native
`prusa_flatpak_launcher.py` adapter in the existing Prusa worker; and
`prusa_flatpak_native_acceptance.py` to require real G-code before activation.
The current `engine_installer_service.py` offers the official stable OSTree
commit and installs it through Flatpak using installer UID 10002. The worker
only reads the staged publisher files. Any existing historical Prusa engine
is preserved; a same-version installation is explicitly refused instead of
overwriting the installed reviewed runtime.

**Merge gates still required:** complete native staging/installer UID10002
proof, all normal CI checks, actual published-version install/activate/rollback/
uninstall, and full official binary MMU/XL/INDX and painting acceptance.
The obsolete `prusa-reviewed-runtime-smoke.yml` workflow is removed in
PR #223, because it could only download a deleted MakerVault-packaged archive.
The retired `_install_reviewed_prusa` download/installation handler and its
upstream-source lookup helper are also removed. The existing engine-store
registry, binary identity checks and version activation still support
previously installed Prusa runtimes. Their files are **not** deleted, migrated,
recompiled or automatically replaced.

The official `prusa-official-flatpak-probe.yml` workflow now provides
native acceptance for the publisher-distributed runtime (including staging,
installer UID10002, isolated worker UID10001 and MMU/XL/INDX paint checks).
Retain legacy archive verification test fixtures as historical regression
evidence unless a separate maintenance pass proves them unused everywhere.

Do not weaken container capabilities or network policy to bypass a failing
test.

The accepted migration design must be a version-scoped, GPG-verified
Flathub deployment readable by worker UID 10001 without requiring writes
to the installed publisher files. Any writable per-job Flatpak state must
live solely in the bounded worker scratch area and be destroyed after
the job. Activation must verify the same OSTree commit/remote identity
that was approved at install time.

A new `prusa_flatpak_identity.py` module rejects incorrect app refs,
non-stable branches, non-Flathub remote origin, non-x86_64 builds, invalid
commit hashes and duplicate identity fields. It is **metadata admission only**;
production must also verify the actual OSTree commit and remote signature.

The implementation is now staged in PR #223 rather than blocked on basic
networkless worker execution. It is **not yet qualified for merge** until
all official native painting/MMU/XL and installer lifecycle checks succeed.

## Status

**Not yet resolved.** The existing source code and existing installed Prusa
runtimes are not missing. The *distribution* for new installs is broken.
A native official-Flatpak discovery/CLI probe is the first step; it is not
itself a production installer repair. Issue #221 remains open until a fresh
official-runtime install, worker-native slicer parity, full installer lifecycle
and production catalog behaviour are validated.

Do not close issue #221, merge a runtime change or declare parity from an
upstream `--version` result alone.
