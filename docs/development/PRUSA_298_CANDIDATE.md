# PrusaSlicer 2.9.8 candidate qualification

This is a source and regression-test record, not a new production default
or proof of feature parity. Existing 2.9.7 installations and all earlier
approved version identities remain untouched. The Engine Manager already
discovers stable signed Flathub versions dynamically and accepts only the
selected immutable commit, staging each version separately. A successfully
installed update does not replace the user's active version. The 2.9.7
no-version profile-catalogue API and version-specific advanced native project
gates are unchanged.

## Upstream evidence (28 December 2026)

- [PrusaSlicer 2.9.8 final release](https://github.com/prusa3d/PrusaSlicer/releases/tag/version_2.9.8)
  was published 10 December 2026. Maintenance fixes include several unsafe
  file-path cases in 3MF projects, config files and G-code, and more secure
  ZIP preset-repository loading. The source tag resolves to
  `9d6d12461f0ac466fa3f923a266a6ba818ef464a`.
- The release's GitHub binaries are Windows and macOS only. Linux is
  distributed via the [official Flathub package](https://flathub.org/apps/com.prusa3d.PrusaSlicer).
  The [publisher packaging commit](https://github.com/flathub/com.prusa3d.PrusaSlicer/commit/46c8105be3afd00072c8bbcbfef030c5ee8ab623)
  identifies 2.9.8. The public x86_64 stable OSTree ref was
  `1e56c9157b538e72cbe2ba68ef8207deb7a37faef3c27a1d7bb760d4ff592bfa`.
  That ref is only a selection token: the hosted workflow must obtain and
  verify the signed matching app and GNOME runtime through the existing
  installer, not treat a URL or metadata string as executable approval.
- The immutable source `PrusaResearch.ini` (1,543,688 bytes, 6,976 parsed
  sections) is byte-identical across 2.9.7 and 2.9.8 and hashes to
  `a6155d92471d3b0ae11bed051bb04a4c1157fd6b05fef22416eafd12bce9c839`.
  Both downloaded source bundles were parsed locally; inherited native
  MK4S 0.4/0.6 nozzle, corresponding Generic PLA/process presets, MMU3
  printer and independent-head XL 2T printer resolved with identical bytes.
  This is source evidence, not native binary acceptance.
- The [Prusa Arachne report](https://github.com/prusa3d/PrusaSlicer/issues/11607)
  remains open; 2.9.8 release notes do not identify an Arachne fix.
  Dedicated cross-engine regression evidence must be assessed separately.
  No wall-generator preference is changed.

## Exact 2.9.8 hosted check

Use the **PrusaSlicer 2.9.8 signed candidate** workflow. It builds the current
Dockerfile.generic, installs the exact official signed application/runtime in
an isolated store under the real installer UID 10002, then runs the candidate
native CLI as the read-only worker UID 10001 with networking disabled. The
same production runner and G-code audits check MK4S 0.4/0.6 plain STL native
presets, the previously qualified MMU3 assigned model fixture, and a
separate XL two-tool candidate using the existing 2.9.7 project dialect.
The workflow verifies positive declared print time/material/volume and nozzle
metadata and exercises the shared thumbnail fallback or preservation without
changing G-code commands. It never sends a file to a printer.

The local lifecycle regression uses test doubles to prove older 2.9.7 active
identity and bytes survive a 2.9.8 installation, explicit activation, then
rollback. The signed native workflow does not require the older Flathub
binary to remain downloadable and does not assert hardware compatibility.
Pending hosted results are not a pass. Retain the existing exact 2.9.7
advanced feature qualification and do not promote new capabilities based on
the source mapping or CLI probe alone.
