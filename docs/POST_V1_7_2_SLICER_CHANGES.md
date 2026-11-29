# MakerVault v1.7.3 — slicer release and upgrade guide

MakerVault **v1.7.3** includes the slicer improvements merged after
[v1.7.2](https://github.com/gavrd7/MakerVault/releases/tag/v1.7.2)
(24 November 2026), together with the native PrusaSlicer integration from
[PR #213](https://github.com/gavrd7/MakerVault/pull/213).
Use the matching v1.7.3 application and slicer GHCR images to run these
features; older v1.7.2 installations do not include them. Native binaries, existing
G-code files and physical printer connections are not silently changed by a
documentation update.

## Changes included in v1.7.3

| PR | Changes visible to users | Boundaries / operator notes |
| --- | --- | --- |
| [#201](https://github.com/gavrd7/MakerVault/pull/201) | Clearer transparent, anti-aliased MakerVault-generated G-code fallback thumbnails | Does not overwrite valid native slicer image blocks or rewrite print commands; previously saved images may need new/repaired output |
| [#202](https://github.com/gavrd7/MakerVault/pull/202), [#205](https://github.com/gavrd7/MakerVault/pull/205) | More dense/mixed plates, up to **200 positioned model instances** under validated resource limits, plus safer separation of rotated models | 200 is an *instance admission ceiling*, not a guarantee that a full bed of large/complex models slices or fits; source/mesh/memory/engine limits remain |
| [#206](https://github.com/gavrd7/MakerVault/pull/206) | Plain single-filament Creality multi-model plates use validated placed STL rather than an incompatible compound 3MF profile route | Does not replace native CFS, painted or modifier job paths; inspect the preview and actual deposited placements |
| [#208](https://github.com/gavrd7/MakerVault/pull/208) | Host/cgroup-aware slicing preparation, repeated-source reuse, bounded concurrency, large G-code exact-layer streaming, and recoverable loading of remaining layers on mobile | Work remains bounded and slower on busy hosts; preview retries preserve detail, do **not** remove moves, and do not change stored G-code |
| [#214](https://github.com/gavrd7/MakerVault/pull/214) | Combined slicer store permission repair, independently managed/verified official Creality and Bambu releases, version-matched native profile sources | **Same four-container Compose stack**; retain existing engine volume and `.env`; installing a newer native engine does not certify all its advanced features |
| [#215](https://github.com/gavrd7/MakerVault/pull/215) | **Open project (.3mf)** accepts supported external slicer archives through the existing geometry-import fallback | An external 3MF imports geometry into a **new one-plate workspace**; original vendor profiles, native painting and editable multi-plate/part structure are **not** restored. MakerVault-created project 3MFs still round-trip their saved settings |
| [#216](https://github.com/gavrd7/MakerVault/pull/216) | Shared geometry-derived thumbnails with real cavities/negative cuts/paint; physical loaded filament slot colour takes precedence, followed by linked spool then saved/native swatch | Optional manual colour override is **thumbnail/display only**, not native extruder assignment, filament physics or printer material database. Valid native thumbnails remain authoritative |

[#204](https://github.com/gavrd7/MakerVault/pull/204) and
[#217](https://github.com/gavrd7/MakerVault/pull/217) were integration/reconciliation
work and do not introduce separate user-facing settings. The early
[#199](https://github.com/gavrd7/MakerVault/pull/199) PrusaSlicer merge was
intentionally undone by [#212](https://github.com/gavrd7/MakerVault/pull/212).
**PrusaSlicer 2.9.7 is the fourth native engine in v1.7.3**, using the
same desktop/mobile preparation tools, installed-version-matched profiles,
MMU and independent XL/INDX topology, multi-swatch painting, native modifiers,
and verified colour/support/seam/fuzzy combinations. Native PrusaSlicer 2.9.7
cannot generate valid MMU multi-material G-code with object-local variable
layer heights; MakerVault rejects that combination. Offline validation does
not prove actual PrusaLink print start or tool pickup.

## Safe upgrade and acceptance

1. Back up database, media, keys, configuration and persistent slicer engine
   storage. Identify the current published image tags first.
2. For v1.7.3, keep the matching application and
   combined slicer image and use `docker compose pull`, then
   `docker compose up -d`. Do not use `docker compose down -v` or replace
   the installed native engine store to fix permissions.
3. Verify the selected engine/version in **View engine installations**; open
   **Search official profiles** again after changing active native versions.
4. For an external 3MF, compare the imported model geometry with the source
   and reselect printer/process/filaments and painting; do not assume the
   originating slicer's project configuration survived conversion.
5. For dense plates, inspect each model's transformed placement and sliced
   G-code. For very large G-code, allow batch loading and use **Retry remaining
   layers** if a mobile connection fails; the viewer must eventually show
   every requested original layer, not a truncated print.
6. Confirm native material/tool assignments separately from thumbnail colours
   and make any printer transfer/start an explicit, separately verified action.

See the [in-repository slicer chapter](guide/3d-printing/slicer.md),
the [Prusa feature acceptance matrix](development/prusa-makervault-parity.md)
and the [public MakerVault guide](https://gavrd7.github.io/MakerVault-docs/slicer/).
