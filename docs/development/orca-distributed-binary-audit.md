# Distributed OrcaSlicer binary audit — initial evidence

This is a factual inventory from [successful binary audit run 47438989372](https://github.com/gavrd7/MakerVault/actions/runs/47438989372), not a licence clearance or declaration of complete Corresponding Source.

## Immutable binaries examined

| Binary | Origin | SHA-256 | Regular files extracted |
| --- | --- | --- | ---: |
| 2.5.0-mv1 | GHCR base image `ghcr.io/gavrd7/makervault-slicer-orca@sha256:7f12df990d059d6a5e889c3cff6ebacd3a7c627fee28ff75e8696bee9c3423f4` | `b30b0ae933e653692cf85a493287a949215ae4c14d547a00203d16dfcadb8054` | 21,824 |
| 2.5.3-mv1 | GitHub release `orcaslicer-2.5.3-mv1` | `ca5d61cafa9a640856797b35235ec774e2c6c03493de8e2ec48a4c28ee83d38b` | 21,900 |

The inspection confirms that the AppImages redistribute bundled runtimes and dependencies beyond the modified Orca executable itself. Both carry Python 3.12, packaged pip 25.0.1, FFmpeg shared libraries (`libavcodec.so.61.3.100`, `libavformat.so.61.1.100`, `libavutil.so.59.8.100`, `libswscale.so.8.1.100`), SQLite, compression libraries and other runtime libraries. The filenames identify potentially relevant components; they do not establish the exact matching source revision, compile-time configuration or licence obligations.

The extracted file search found these explicit notice paths in both payloads:

- `lib/python/lib/python3.12/LICENSE.txt`
- `lib/python/lib/python3.12/site-packages/pip-25.0.1.dist-info/LICENSE.txt`
- `resources/web/include/swiper/LICENSE`

This filename search is limited: other notices might exist under different names, and software may have been statically linked. It is **not** evidence that notices for all included components are present.

### Difference between 2.5.0 and 2.5.3

The 2.5.0 payload includes `lib/orca-runtime/libexpat.so.1.9.1`; that filename was not found in the 2.5.3 inventory. Both have other runtime differences; do not transfer one version's dependency clearance to the other.

## Verified upstream dependency source candidates

Both exact Orca source revisions' `deps/FFMPEG/FFMPEG.cmake` specify [FFmpeg n7.0.3](https://github.com/FFmpeg/FFmpeg/tree/n7.0.3), source archive SHA-256 `DEEDCABE339165214A3637DF4C86A507AEF0D793CF8774FF68735F4737E8DDBC`. The Linux recipe selects shared libraries, without explicitly enabling GPL components. FFmpeg [LICENSE.md](https://github.com/FFmpeg/FFmpeg/blob/n7.0.3/LICENSE.md) says the default build is LGPL-2.1-or-later, with optional GPL portions under their own conditions. The exact installed library build configuration is not independently established by inspecting that source recipe.

Both exact Orca revisions' `deps/python3/python3.cmake` specify [CPython 3.12.13](https://github.com/python/cpython/tree/v3.12.13), source archive SHA-256 `c08bc65a81971c1dd5783182826503369466c7e67374d1646519adf05207b684`, governed by [CPython's licence and historical notices](https://github.com/python/cpython/blob/v3.12.13/LICENSE). The source-review workflow now includes **the complete FFmpeg and CPython pinned source tarballs** in both review archives, checks their hashes, and retains them alongside original Orca build scripts. [Source review run 47443002030](https://github.com/gavrd7/MakerVault/actions/runs/47443002030) passed for both versions.

These are *strong, version-specific source candidates*, **not** proof of correspondence for every bundled library. In particular, the FFmpeg libraries have different binary checksums between the two AppImages despite the same upstream revision in their recipes, so a per-binary audit is required. Library version strings are not a substitute for build logs, provenance or actual configure flags.

## Evidence comparison and reproducibility

[Binary audit run 47439562425](https://github.com/gavrd7/MakerVault/actions/runs/47439562425) completed successfully with separate SHA-256-verified libraries, file lists and ELF `DT_NEEDED` inventories. The current workflow also creates `runtime-library-comparison.md` using the checked-in [comparison script](../../scripts/orca_binary_manifest_report.py), so a reviewer can distinguish:

- identical packaged library hashes between 2.5.0 and 2.5.3;
- different hashes needing independent binary/source correspondence checks; and
- libraries only present in one version (for example, the 2.5.0 Expat shared library).

These hash comparisons establish **binary byte identity only**. Do not infer the applicable licence, source commit, configuration or applicable system-library exception from matching hashes.

## Upstream host-vs-bundled library policy

Both exact Orca source revisions contain the **same** [AppImage library policy](https://github.com/OrcaSlicer/OrcaSlicer/blob/40c05129f566f3aef354ef4f9a6b3761fc678365/scripts/appimage_lib_policy.sh) (Git blob `81936d83c68936d187d45aaf1672eafda4a2e620`). The policy deliberately resolves glibc, graphics/Wayland, WebKit/GTK, GStreamer, font and several other host-specific libraries **from the host**, while the AppImage includes the smaller `lib/orca-runtime` set. Upstream [check_appimage_libs.sh](https://github.com/OrcaSlicer/OrcaSlicer/blob/40c05129f566f3aef354ef4f9a6b3761fc678365/scripts/check_appimage_libs.sh) audits direct ELF dependencies against that policy.

The original executable's `DT_NEEDED` list includes many host-only libraries; **a referenced host library must not be confused with a library bundled inside the distributed AppImage**. The extracted file inventory, not `DT_NEEDED` alone, establishes which shared libraries were actually shipped. This narrows the concrete source/notice review, although the formal licence-specific system-library exception must still be evaluated and any statically linked code remains in scope.

## Original build-log evidence (not just source-recipe assumptions)

The original [reviewed Orca 2.5.3 build, Actions run 46809657946](https://github.com/gavrd7/MakerVault/actions/runs/46809657946), job `143216372198`, shows a **dependency cache miss**, followed by the actual `dep_FFMPEG` n7.0.3 source download, configure, compile and install. Its FFmpeg configure output explicitly reports **`License: LGPL version 2.1 or later`** at 2026-12-02 04:33:12 UTC; this is stronger than inferring the FFmpeg licence from `deps/FFMPEG/FFMPEG.cmake`. The build also downloaded and configured `dep_python3` from the pinned CPython recipe and installed Ubuntu `libsqlite3-0` package version `3.45.1-1ubuntu2.11`. These findings establish the original dependency build's recorded inputs and configuration, **not** automatically a byte-level connection to every library copied into the final AppImage.

The original [2.5.0 acceptance build, Actions run 43789319270](https://github.com/gavrd7/MakerVault/actions/runs/43789319270), job `133043919407`, restored both the prebuilt dependency prefix (`orca-v2.5.0-40ecc66f-ubuntu2404-gcc-deps-v2`) and AppImage candidate (`orca-v2.5.0-40ecc66f-ubuntu2404-reviewed-appimage-v1`) from caches. **That run did not compile FFmpeg or the AppImage afresh.** Do not transfer the 2.5.3 configure licence finding to the 2.5.0 binary without tracing the original cache-producing run. The 2.5.0 acceptance runner happened to install Ubuntu `libsqlite3-0` `3.45.1-1ubuntu2.9` during its separate test-container construction; that is not proof of the cached AppImage's SQLite provenance.

## Exact redistributed runtime-library scope

The successful [binary audit run 47445270944](https://github.com/gavrd7/MakerVault/actions/runs/47445270944) compared the SHA-256 of every regular file under `lib/orca-runtime` in the two *verified* AppImages. There are **13 distinct library paths**, not an unknown number of dynamically packaged runtime libraries. This is a narrower scope than the full static-linkage/dependency audit:

| Component group | Shipped binary paths | Comparison | Source / notice status |
| --- | --- | --- | --- |
| FFmpeg | `libavcodec.so.61.3.100`, `libavformat.so.61.1.100`, `libavutil.so.59.8.100` | Different SHA-256 values | FFmpeg n7.0.3 is pinned in both upstream build recipes; source tarball included in the source review, full LGPL/GPL texts now packaged, **build configuration not yet independently evidenced** |
| FFmpeg scaler | `libswscale.so.8.1.100` | Identical | Same upstream source candidate, licence and build-configuration caveat |
| CPython | `libpython3.12.so.1.0` | Different | CPython 3.12.13 pinned in both recipes; source tarball included, PSF licence now packaged; exact binary build flags remain to be reconciled |
| SQLite | `libsqlite3.so.0.8.6` | Different | Exact Ubuntu versions identified from shipped bytes: 2.5.0 = `3.45.1-1ubuntu2.9`; 2.5.3 = `3.45.1-1ubuntu2.11`; corresponding source candidates archived |
| bzip2 | `libbz2.so.1.0.4` | Identical | Exact packaged binary recorded; source and copyright correspondence still to verify |
| XZ | `liblzma.so.5.4.5` | Identical | Exact packaged binary recorded; source and copyright correspondence still to verify |
| ncurses | `libncursesw.so.6.4`, `libpanelw.so.6.4`, `libtinfo.so.6.4` | Identical | Exact packaged binaries recorded; source and copyright correspondence still to verify |
| zlib | `libz.so.1.3` | Identical | Exact packaged binary recorded; source and copyright correspondence still to verify |
| Expat | `libexpat.so.1.9.1` | Only 2.5.0 | Byte-identical to Ubuntu `2.6.1-2ubuntu0.6`; exact source and copyright included in version-specific review archive |

The 2.5.0 and 2.5.3 AppImage runtime-library differences are verified by the `runtime-library-comparison.md` artifact. The full Python standard library, Python wheels, packaged data, source-level static dependencies and any other ELF executables are **additional scope**; thirteen is not a count of *all* third-party works in the AppImage. The explicit pending source/notice rows above must be investigated rather than silently treating host-resolved-library policy as a licence exception for copies bundled inside the AppImage.

## Verified Ubuntu runtime package correspondence

[Binary audit run 47451511502](https://github.com/gavrd7/MakerVault/actions/runs/47451511502) compared the SHA-256 of the shipped files against the Ubuntu 24.04 runner's installed files and queried their exact distro source package identities. The following matches are byte-identical, not merely matching SONAMEs.

| Source package | Exact Ubuntu source version | Shipped files | Verified binary |
| --- | --- | --- | --- |
| [bzip2](https://launchpad.net/ubuntu/+source/bzip2/1.0.8-5.1ubuntu0.1) | `1.0.8-5.1ubuntu0.1` | libbz2.so.1.0.4 | Both |
| [xz-utils](https://launchpad.net/ubuntu/+source/xz-utils/5.6.1+really5.4.5-1ubuntu0.4) | `5.6.1+really5.4.5-1ubuntu0.4` | liblzma.so.5.4.5 | Both |
| [ncurses](https://launchpad.net/ubuntu/+source/ncurses/6.4+20240113-1ubuntu2.2) | `6.4+20240113-1ubuntu2.2` | libncursesw.so.6.4, libpanelw.so.6.4, libtinfo.so.6.4 | Both |
| [zlib](https://launchpad.net/ubuntu/+source/zlib/1:1.3.dfsg-3.1ubuntu2.3) | `1:1.3.dfsg-3.1ubuntu2.3` | libz.so.1.3 | Both |
| [sqlite3](https://launchpad.net/ubuntu/+source/sqlite3/3.45.1-1ubuntu2.11) | `3.45.1-1ubuntu2.11` | libsqlite3.so.0.8.6 | 2.5.3 only |

The original current-runner comparison identified six packaged Ubuntu runtime-library paths in Orca 2.5.0 and seven in 2.5.3. The later historical-package audit resolved the remaining 2.5.0 SQLite and Expat copies. Matching-version source descriptors and copyright notices are included in the successful version-specific review archives; see the historical correspondence section below. Exact binary identities and source inclusion do not alone establish a system-library exception or complete static-linkage correspondence.

The historical SQLite and Expat copies were not available on the current audit runner; archived Ubuntu binaries identified them byte-for-byte. FFmpeg and CPython sources are separately pinned and archived, although their full binary build flags still require reconciliation. Do not use the newer SQLite package for the older AppImage.

## Historical SQLite and Expat verification gate

The automated binary audit now downloads historical Ubuntu 24.04 AMD64 package candidates directly from Launchpad rather than relying on the runner's moving APT index. It compares the extracted library **bytes** with the original SHA-256-verified Orca 2.5.0 AppImage and records `historical-ubuntu-package-matches.tsv` in the audit artifact.

- SQLite candidate: `libsqlite3-0 3.45.1-1ubuntu2.9`, suggested by the original 2.5.0 test environment. This is not assumed to be the cached AppImage's SQLite until the comparison reports `MATCH`.
- Expat candidates: Ubuntu's `libexpat1 2.6.1-2ubuntu0.3` through `2.6.1-2ubuntu0.6`. A filename/version match alone is **not** sufficient.
- On `MATCH`, preserve the candidate package checksum, resolve its exact source package and copyright notice, and add it to the corresponding-source review. An `unavailable` or `different` result leaves the component unverified; never silently substitute an arbitrary newer release.

The same inventory records GNU build IDs and compiler notes, which may help locate unmatched package builds. These fields identify potential provenance, not their corresponding source or licences. The candidate probes do not change or rebuild any binary.

## Historical distro correspondence confirmed (5 December 2026)

[Audit run 47465277515](https://github.com/gavrd7/MakerVault/actions/runs/47465277515) reported exact byte matches against the original, checksum-verified **Orca 2.5.0** AppImage:

| Distributed library | Ubuntu binary package version | Downloaded .deb SHA-256 | Result |
| --- | --- | --- | --- |
| `libsqlite3.so.0.8.6` | `libsqlite3-0 3.45.1-1ubuntu2.9` | `e04c9d3cf7d0fc4d63332bea2395280550a0b5daef35d19c3c079fc2e96a92e5` | Byte-identical |
| `libexpat.so.1.9.1` | `libexpat1 2.6.1-2ubuntu0.6` | `494b8e672f722130c6bca6a7bc4cc31a43ca891a31d60d868bfdd699a3c20b13` | Byte-identical |

The source-package identities are `sqlite3 3.45.1-1ubuntu2.9` and `expat 2.6.1-2ubuntu0.6`, respectively. The Orca source-review workflow now retrieves their historical Launchpad source descriptors and referenced files and saves the `debian/copyright` notices in the 2.5.0 archive. **That new source archive change still requires an independent successful workflow run.** This evidence resolves the previously unknown library *binary provenance*, not all statically linked dependency/source obligations.

## Full extracted-payload file and notice review

The retained [2026-12-05 binary inventory](https://github.com/gavrd7/MakerVault/actions/runs/47465277515) lists **21,824 files in 2.5.0** and **21,900 files in 2.5.3**. Across those extracted files, the automated licence-name search finds three explicit standalone notice files per version:

- `lib/python/lib/python3.12/LICENSE.txt` (CPython licence and historical notices).
- `lib/python/lib/python3.12/site-packages/pip-25.0.1.dist-info/LICENSE.txt` (installed pip distribution licence).
- `resources/web/include/swiper/LICENSE` (bundled web component).

The only visible `.dist-info` package in each shipped `site-packages` inventory is **pip 25.0.1**, which includes `pip/_vendor/vendor.txt` enumerating vendored Python code. This narrows the Python-wheel review: the archive is **not** shown to contain an unbounded set of separately installed wheel distributions. It does not prove every vendored Python module or JavaScript asset has received all applicable notices, and it does not cover statically linked C++ libraries.

The ELF build-ID inventory records separate GNU build IDs and compiler comments for the FFmpeg/CPython libraries, identifying the Ubuntu GCC 13.3.0 compilation environment for the 2.5.0 candidates. Treat these as provenance evidence, not reproducible-build or licence assertions. A complete corresponding-source determination still requires reconciliation of dependency build recipes and linkage with the final payload.

## Outstanding evidence to obtain

1. Match dynamic ELF dependencies and bundled Python distributions to the actual dependency source revisions, licence notices and build flags. The updated binary audit emits ELF DT_NEEDED/RPATH/RUNPATH and packaged Python metadata to support this review.
2. Inspect the original build logs and dependency caches to establish whether each bundled non-system component was built from the upstream download URL/tag, including patch sets, and which source versions and configuration were used.
3. Identify any statically linked components. Evaluate specific licence conditions, including the actual FFmpeg build configuration, without assuming a licence from the library filenames.
4. Establish public, durable access to the required complete source (including externally fetched non-system dependency source where required), build/install scripts and notices for **each** distributed binary.
5. Confirm that bundled font and logos have sufficient licence/trademark treatment; an exact upstream byte match is provenance only.

**Conclusion:** Existing source reconstruction archives and CI results are valuable evidence but cannot yet justify publishing them as complete Corresponding Source. Do not merge this PR as a compliance declaration or trigger the source-publication workflow until the outstanding evidence has been reconciled.

## Post-merge runtime configuration evidence

The binary audit includes a read-only configuration collector for each immutable, SHA-256-verified AppImage. The `2.5.0-runtime-configuration.json` and `2.5.3-runtime-configuration.json` artifacts associate each shipped FFmpeg library's own checksum with embedded version, licence and configure-command candidates. The upstream [FFmpeg version functions](https://github.com/FFmpeg/FFmpeg/blob/n7.0.3/libavcodec/version.c) document why these literals are meaningful. The collector also parses literal CPython `_sysconfigdata*.py` build metadata without importing it.

Missing or conflicting literals are review gaps, not success. A unique embedded configuration is stronger direct evidence than assuming the cached 2.5.0 library used the 2.5.3 build flags; nevertheless, it is not a complete source provenance or licence determination. Compare the report with the version-specific upstream recipes, original cache/build records and source payloads. Static-linkage, artwork and final approval remain separate gates. No distributed binary is rebuilt or republished by this audit.

### Direct evidence obtained from both distributed binaries

[Audit run 47510794689](https://github.com/gavrd7/MakerVault/actions/runs/47510794689), job `145645358050`, completed the immutable binary retrieval and configuration extraction steps. The captured [configuration report](orca-runtime-configuration-evidence.json) preserves the per-library SHA-256, full literal values and CPython build metadata from that run, not an inference from the later build.

- Each of the four shipped FFmpeg libraries (libavcodec, libavformat, libavutil, libswscale), in **both** AppImages, reports one embedded `LGPL version 2.1 or later` literal and the same configuration candidate. It contains `--enable-shared --enable-openssl`, the same restricted decoder/filter/protocol selections as the pinned Orca Linux recipe, and no `--enable-gpl`, `--enable-version3` or `--enable-nonfree` option. This resolves the previous absence of direct configuration evidence for the historical 2.5.0 binary; the OpenSSL linkage and other applicable obligations still require review.
- The libavcodec FFmpeg version literals are **v2.5.0 and v2.5.3**, respectively, not FFmpeg n7.0.3. The upstream [FFmpeg n7.0.3 version generator](https://github.com/FFmpeg/FFmpeg/blob/n7.0.3/ffbuild/version.sh) runs `git describe` from the extracted source directory before falling back to RELEASE; the tag tree has RELEASE (7.0.3) but no VERSION file. A local fixture using this exact script in a non-Git extracted subdirectory of a parent Git repository reproduced both Orca tags. Parent checkout discovery plausibly explains these literals; they must not be treated as independent FFmpeg release identifiers. The precisely pinned recipe and original 2.5.3 download log remain source provenance evidence.
- Both shipped CPython `_sysconfigdata__linux_x86_64-linux-gnu.py` files are byte-identical (SHA-256 `9b69aadd2612616677c1c9c0a5174536344ce8abd13ec5e5df96a4e4ccd5af83`) and record Python 3.12, GCC, shared optimized builds, OpenSSL from the Orca dependency prefix, no static libpython and disabled test modules. This is direct evidence of common recorded configuration despite different libpython hashes; it does not independently establish full patch-level provenance.

The static dependency review and complete source offer are still mandatory. These findings narrow the remaining audit rather than declaring either binary compliant.
