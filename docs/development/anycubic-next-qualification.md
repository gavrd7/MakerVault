# Anycubic Slicer Next integration qualification

Status: **development only**. This is not an approved slicer runtime or a statement of hardware compatibility.

## Upstream and distribution

- Source: https://github.com/ANYCUBIC-3D/AnycubicSlicerNext (AGPL-3.0, OrcaSlicer-derived).
- Official desktop downloads: https://www.anycubic.com/slicerNextDownload.
- The upstream GitHub repository currently has no published GitHub Releases assets. Do **not** assume the Orca release asset naming scheme or hard-code one manufacturer's current version.
- Anycubic advertises Windows, macOS (Intel/Arm), and an Ubuntu 24.04 Linux download. A desktop download does **not** establish compatibility with MakerVault's isolated Debian runtime.
- Next step: inspect the official download manifest/API and immutable checksums; confirm Linux executable/CLI and dependencies in an isolated worker before enabling installation. Reject HTML pages, unsigned redirects, ambiguous filenames, or mutable URLs without a verified digest.

## Native integration contract

1. Extend the existing installer/release discovery and isolated engine-store flows with a separate `anycubicslicernext` engine key. Install, update, rollback, and uninstall must remain version-driven, never pinned to a single release.
2. Keep upstream executable and original native printer/process/filament presets; map MakerVault's existing editor state into temporary Orca-family JSON/3MF representations without mutating saved presets.
3. Compare native CLI switches, preset inheritance, custom 3MF annotations, G-code metadata and printer/filament compatibility with upstream Orca, Snapmaker Orca and Elegoo before enabling jobs.
4. Qualify STL, 3MF, multi-object, native colour/seam/support/fuzzy painting, variable layers, positive/negative modifiers, prime towers, and mixed feature combinations with official native-binary A/B fixtures. No silent feature dropping.
5. Use the shared preview/thumbnail, filament-colour, bed, engine manager, and native material-routing infrastructure. Do not add another UI or build a custom slicer.
6. Preserve fail-closed worker admission and exact installed-version identity. Printer submission is a separate capability from offline G-code production.

## Kobra X, ACE and future machines

- A single-nozzle, multi-filament machine is **not** a multi-toolhead machine. Virtual slicer tools, internal extruder-settings vectors and physical ACE feeder slots have separate identities.
- Native Kobra X four-colour capability and ACE 2 Pro/ACE Gen 2 expansion must not be reduced to a fixed four-slot assumption. Derive actual supported palette from selected machine profile, installed module topology and qualified protocol, with no arbitrary four-colour UI cap.
- Validate native purge/flushing, cut/retract, material transitions, prime tower, per-filament temperatures, and generated G-code against the target printer profile.
- ACE Pro, ACE 2 Pro and later successors must use explicit device-family adapters if protocols differ. Never silently substitute one family's slot indexes for another.
- Hardware printer submission and live ACE mapping remain unverified until dedicated fixtures or hardware tests prove protocol correctness. Offline slicing can be qualified independently.

## Merge gates

- [ ] Verified official cross-platform distribution and immutable digest/version discovery
- [ ] Installation/update/uninstallation through the existing engine store
- [ ] Exact Linux runtime identity and native CLI execution
- [ ] Official Anycubic preset import and inheritance
- [ ] Feature-parity fixture coverage (including combinations) without arbitrary restrictions
- [ ] Kobra X single-nozzle multi-filament tool/feeder semantics
- [ ] ACE family differences, safe physical mapping and capability reporting
- [ ] Shared UI/profile/version/thumbnail integration
- [ ] End-to-end CI and documented hardware-only validation gaps

The initial `slicer_anycubic_topology.py` module is a deliberately small safety foundation, **not** an engine activation.
