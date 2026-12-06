# Reviewed Orca static-dependency evidence

**Scope:** Published MakerVault-reviewed Orca 2.5.0 and 2.5.3 AppImages. This is a provenance/release-review record, **not** a conclusion that every static library below was linked into the final binary or that complete Corresponding Source has been provided.

## Concrete original-build evidence

The original [2.5.3 build run](https://github.com/gavrd7/MakerVault/actions/runs/46809657946), job `143216372198`, logs **142 distinct `Linking C/CXX static library` build outputs**. They include approximately 24 Boost archives and other groups:

| Build group | Observed archive examples | What still needs verifying |
| --- | --- | --- |
| Boost | `libboost_filesystem.a`, `libboost_url.a`, `libboost_json.a` | Exact source revision and final executable linkage |
| Geometry / CAD | `libqhullstatic_r.a`, `libslvs.a`, `libadmesh.a`, multiple `libTK*.a` (Open CASCADE) | Exact input source tarballs, licence notices, inclusion in binary |
| Graphics / geometry data | `libpng16.a`, `libjpeg.a`, `libturbojpeg.a`, `libdraco.a`, `libopencv_world.a` | Precise dependency versions and licence notices |
| C++ runtime dependencies | `libtbb.a`, `libtbbmalloc.a`, `libopenvdb.a`, `libblosc.a`, OpenEXR/Imath libraries | Build configuration and whether any static code is distributed |
| UI | Many `libwx*.a` (wxWidgets 3.3 naming), `libglfw3.a` | Final-link evidence and source/notice availability |
| Connectivity | `libdatachannel.a`, `libusrsctp.a`, `libjuice.a`, `libcurl.a` | Licence/source for any code incorporated into object files |
| Other | `libexpat.a`, `libnlopt.a`, `liblibnoise_static.a`, `libzlibstatic.a` | Distinguish static archives from independently bundled shared libraries |

The source-review archive already preserves the exact upstream `deps/` recipes and their URL, tag and hash declarations, and the original patch/build workflow. **It does not currently include the complete downloaded source payload for every external dependency listed above**. A build-output filename alone does not establish final linkage, nor does a dependency recipe prove the source package was downloaded in a cached historical build.

The original [2.5.0 acceptance run](https://github.com/gavrd7/MakerVault/actions/runs/43789319270) restored its dependency prefix and AppImage from caches rather than rebuilding all dependencies. Do not infer its precise static linkage or source inputs from the later 2.5.3 build.

## Original final-application configure evidence

The same 2.5.3 job records specific libraries being selected for **application configuration** rather than merely built in the dependency prefix:

- At 2026-12-02 05:17 UTC, the application CMake configure output reports `OpenSSL libraries: .../libssl.a;.../libcrypto.a`.
- The same configure stage reports `Found wxWidgets` with explicitly named static `libwx_gtk3u_*.a` archives.
- Another configure output lists `libjpeg.a`, `libpng.a` and `libzlibstatic.a` as extra dependencies.
- At 06:16 UTC the build logs the final application executable `src/Release/orca-slicer`.

This is **stronger evidence that static archives were configured as application inputs** than the standalone dependency-build count. It is still not a complete final-link map or proof of every linked archive's inclusion. The exact sources/patches, reciprocal licence obligations and packaged notices for **OpenSSL, wxWidgets, JPEG, PNG and zlib**, in particular, must be covered by the Corresponding Source review.

## Pinned static-source candidates added to review archives

The 2.5.0 and 2.5.3 Orca upstream dependency recipes were independently compared and pin **the same** inputs for the following known static app dependencies. Their source archives are now collected for **both** versions; the SHA-256 values below are the original Orca CMake source integrity declarations.

| Source component | Original upstream identity | Source integrity |
| --- | --- | --- |
| OpenSSL | `OpenSSL_1_1_1w` | `2130E8C2FB3B79D1086186F78E59E8BC8D1A6AEDF17AB3907F4CB9AE20918C41` |
| libjpeg-turbo | `3.2.0` | `1b4c2cb6cba1ca5e53b9e85eeeab02154cab4b70894c96e97a9c747a26d19d63` |
| libpng | `v1.6.59` | `6fd97a1e5e2ac55cec0a538a9800a351eb3844086736291844ebd12db72ba433` |
| zlib (static build source) | `v1.2.13` | `c2856951bbf30e30861ace3765595d86ba13f2cf01279d901f6c62258c57f4ff` |
| Orca-deps-wxWidgets | Git commit `b44c39c100975a0ac0e46f937aa3f3eae5e18631` | Exact Git SHA, including the three CMake-selected third-party submodules; archived with a computed checksum |

The source-review job validates each CMake recipe against these identities, retrieves complete source archives or the pinned repository, and records checksums. The publication job refuses source archives that lack them. The build's customized zlib patch and the wxWidgets build options remain in the original Orca dependency recipe included in the review archive.

These are **source candidates**, not a blanket clearance for all 142 dependency-build archives. The new retrieval steps and versioned archive checks require successful CI verification.

## Release gate

Before labelling the archives **complete Corresponding Source** or distributing them as a compliance offer, compare the actual linker link maps/commands and packaged ELF symbols with these build outputs; identify which external packages were incorporated into the distributed binary; preserve their exact source, modifications, applicable notices and installation scripts. Retain version-specific evidence for both AppImages and inherited GHCR layers. Upstream build recipes and the verified source tarballs already collected remain useful, but these additional checks are not automatically satisfied by passing CI.


## Additional source candidate acquisition after PR #231

A direct comparison of both exact upstream revisions' dependency recipes established 20 further identical URL/SHA-256 pairs, recorded in the [candidate manifest](../../scripts/orca_static_source_candidates.tsv). The source-review workflow checks each declared identity against the version-specific recipe, downloads the source and verifies the bytes. The controlled publisher requires the expanded manifest and hashes, so an older review artifact cannot bypass this additional source acquisition.

| Component | Source archive |
| --- | --- |
| Boost | [Boost-boost-1.84.0.tar.gz](https://github.com/boostorg/boost/releases/download/boost-1.84.0/boost-1.84.0.tar.gz) |
| CGAL | [CGAL-CGAL-6.2.1.zip](https://github.com/CGAL/cgal/releases/download/v6.2.1/CGAL-6.2.1.zip) |
| Qhull | [Qhull-v8.0.2.zip](https://github.com/qhull/qhull/archive/v8.0.2.zip) |
| SLVS | [SLVS-4d8704523e4bf212fadf5189f92484244f670fea.zip](https://github.com/JacobStoren/SolveSpaceLib/archive/4d8704523e4bf212fadf5189f92484244f670fea.zip) |
| TBB | [TBB-v2021.5.0.zip](https://github.com/oneapi-src/oneTBB/archive/refs/tags/v2021.5.0.zip) |
| OpenVDB | [OpenVDB-a68fd58d0e2b85f01adeb8b13d7555183ab10aa5.zip](https://github.com/tamasmeszaros/openvdb/archive/a68fd58d0e2b85f01adeb8b13d7555183ab10aa5.zip) |
| Blosc | [Blosc-v1.17.0_tm.zip](https://github.com/tamasmeszaros/c-blosc/archive/refs/heads/v1.17.0_tm.zip) |
| OpenEXR | [OpenEXR-v2.5.5.zip](https://github.com/AcademySoftwareFoundation/openexr/archive/refs/tags/v2.5.5.zip) |
| OCCT | [OCCT-V8_0_1.zip](https://github.com/Open-Cascade-SAS/OCCT/archive/refs/tags/V8_0_1.zip) |
| Draco | [Draco-1.5.7.zip](https://github.com/google/draco/archive/refs/tags/1.5.7.zip) |
| OpenCV | [OpenCV-4.14.0.tar.gz](https://github.com/opencv/opencv/archive/refs/tags/4.14.0.tar.gz) |
| GMP | [GMP-gmp-6.3.0.tar.xz](https://ftp.gnu.org/gnu/gmp/gmp-6.3.0.tar.xz) |
| MPFR | [MPFR-mpfr-4.2.2.tar.bz2](https://ftp.gnu.org/gnu/mpfr/mpfr-4.2.2.tar.bz2) |
| Eigen | [Eigen-eigen-5.0.1.zip](https://gitlab.com/libeigen/eigen/-/archive/5.0.1/eigen-5.0.1.zip) |
| Cereal | [Cereal-v1.3.0.zip](https://github.com/USCiLab/cereal/archive/refs/tags/v1.3.0.zip) |
| GLFW | [GLFW-3.4.zip](https://github.com/glfw/glfw/archive/refs/tags/3.4.zip) |
| NLopt | [NLopt-v2.5.0.tar.gz](https://github.com/stevengj/nlopt/archive/v2.5.0.tar.gz) |
| libnoise | [libnoise-1.0.zip](https://github.com/SoftFever/Orca-deps-libnoise/archive/refs/tags/1.0.zip) |
| CURL | [CURL-curl-7_75_0.zip](https://github.com/curl/curl/archive/refs/tags/curl-7_75_0.zip) |
| wxInspector | [wxInspector-v1.0.0.zip](https://github.com/Noisyfox/wxInspector/archive/refs/tags/v1.0.0.zip) |

This is an intentionally broader candidate set, not a claim of final linkage or complete source. Assimp is conditional on the CMake version; DataChannel uses a Git tag and submodules; Expat recipes differ between the two upstream commits. These require independent selection/provenance review. Build flags differ even when download URLs and hashes match (for example, the Boost and OCCT recipe Git blobs differ). Review actual build and shipped binary evidence before approving publication. No artwork permissions are asserted.

## Conditional and Git-based source candidates

Both exact Orca Assimp recipes select 5.3.1 for CMake older than 3.22 or 5.4.3 otherwise, with pinned SHA-256 for each tarball. Both candidates are now retained and hash-checked rather than guessing the historical selection. The original Linux recipe enables Assimp's bundled zlib; its sources and notices are included in the Assimp source trees. Actual historical linker inputs remain to be confirmed.

Both DataChannel recipes specify [v0.24.5](https://github.com/paullouisageneau/libdatachannel/tree/v0.24.5), resolved to Git commit `443f6934d9007eb7076ab7825ba330f355fcbead`. The review now checks out the exact commit and recursively initializes Git-pinned submodules (plog, usrsctp, libjuice, json and libsrtp), rejects a missing or mismatched submodule and records their commits and the resulting source archive checksum. The recipe disables media and WebSocket support; the broader recursive source snapshot is evidence, not proof every submodule is linked. The tag's current commit is not a substitute for historical cache provenance.

The exact 2.5.0 Expat recipe refers to the vendored `deps/EXPAT/expat` tree already retained in the reconstructed source. The exact 2.5.3 recipe instead pins [Expat 2.10.0](https://github.com/libexpat/libexpat/releases/tag/R_2_10_0), SHA-256 `5466a341f9c692ef7a958a6881311be597f8e1ce345984cf78414f54793dea4c`, which is now included in the 2.5.3 review archive. These are static-source candidates distinct from the previously byte-matched Ubuntu shared-library source. The source archive licence check now also checks the root notices for both Assimp downloads, the DataChannel snapshot and the 2.5.3 Expat download. Publication requires the expanded source manifest and new checksum records; manual approval remains necessary.

The [previous PR-head source review](https://github.com/gavrd7/MakerVault/actions/runs/47510958688) passed both versions with the original 20 candidates and uploaded artifacts. This new expansion requires fresh CI; it does not establish final binary linkage or grant legal clearance.

## Main application ELF symbol and additional notice review

The expanded source archive [run 47512306722](https://github.com/gavrd7/MakerVault/actions/runs/47512306722) succeeded for both original binary identities. Both Assimp candidates and recursive DataChannel source were hash-verified, including all five identical Git submodule revisions. The 2.5.3 Expat tarball passed its pinned checksum. The original notice checker verified 11 and 12 root notice files respectively.

Original reviewed build workflows cached only the installed dependency prefix and the AppImage, and uploaded only the AppImage. No retained linker map was identified. The binary audit now examines defined symbols in the regular and dynamic symbol tables of the exact shipped `bin/orca-slicer` ELF. It records SHA-256, table availability, counts, and limited examples per dependency namespace/API. Imported/undefined symbols are excluded; counts may overlap between symbol tables. Absence of a symbol is not proof that a library was absent: stripping, inlining, LTO and hidden visibility can obscure linkage. This is supplementary evidence, not a substitute for historical linker commands.

The source-review workflow also generates a notice-name inventory across every supported ZIP/tar source archive, including nested vendored source notices. A zero-match archive is explicitly reported, not treated as compliant. The known required root-notice gate remains in force.

### Separate uv executable

Both actual AppImage ELF inventories include `resources/tools/uv/uv`. The two exact Orca CMake recipes pin different official Astral release archives: 2.5.0 uses uv 0.11.21 (source commit `5aa65dd7ad0067a6b702bf490c8c2ffe25c50f39`), 2.5.3 uses uv 0.13.7 (source commit `316c827e058c16b71d5c507a20729c2995a7bcce`). The audit downloads each checksum-pinned official release and compares the shipped executable bytes without running it. The source review retains the exact tagged source, Cargo.lock and both unchanged MIT/Apache 2.0 notices, and packaging CI verifies those upstream notice blobs in all image recipes. Rust transitive crates and their applicable notices remain subject to review; the tagged uv repository alone is not a claim of complete transitive source coverage.

The new workflow evidence must be checked before treating these changes as verified. No runtime binary is rebuilt or published.

## Post-merge archive review and notice-name false negatives

[Main review run 47523291084](https://github.com/gavrd7/MakerVault/actions/runs/47523291084) completed both jobs against merge commit `86dd5c78440638b4258b683740aafecc8560c7ad`. The uploaded artifacts are temporary (expire 2026-12-19). The 2.5.0 job checked 45 source archives; 2.5.3 checked 44. The original generic filename inventory found zero notice-like names in three archives; inspection of their exact upstream source identities establishes more precise evidence:

| Candidate | Exact evidence | Interpretation / remaining review |
| --- | --- | --- |
| Blosc | [LICENSES/BLOSC.txt](https://github.com/tamasmeszaros/c-blosc/blob/v1.17.0_tm/LICENSES/BLOSC.txt), blob `22a66d100c44cd404f537eaf8534b1f12bb376e7` | The previous filename-only scanner missed the component-named notice inside LICENSES. The notice is preserved verbatim in image recipes; the archived blob is checked against the recipe-pinned ZIP. Other enabled codecs and their applicable notices still require linkage review. |
| libnoise | [src/noisegen.cpp](https://github.com/SoftFever/Orca-deps-libnoise/blob/1.0/src/noisegen.cpp), blob `6004c47cba67ce9b8062b558308f9a474a658fbc` | Source header identifies Jason Bevins and LGPL-2.1-or-later, and refers to COPYING.txt. A standalone licence was not found by the original archive scan. The full LGPL-2.1 text is already in the review's FFmpeg source archive and separately packaged; the header is retained and checked, but the libnoise relinking/reciprocal requirements remain open. |
| wxInspector | [README.md](https://github.com/Noisyfox/wxInspector/blob/v1.0.0/README.md), blob `03f7ade011036f9d7f2677f5301a4bbfa4e6ed0e` | Upstream declares the wxWindows licence and acknowledges the wxPython inspection port. The README is preserved and checked; the exact wxWidgets licence text is already included separately. Review the port's notices and whether it was actually linked before asserting coverage. |

A new declaration-evidence TSV distinguishes full notice files from licence declarations. The controlled publisher validates the exact declaration blobs again. The inventory now recognizes component-named text inside LICENSES directories; an absent standalone file is not silently treated as successful licence clearance.

### uv transitive source candidates

Both exact uv Cargo.lock files exclusively reference crates.io for external package sources (uv 0.11.21: 656 registry and 70 workspace packages; uv 0.13.7: 654 registry and 90 workspace packages). The review now downloads each registry package from the official crate archive endpoint, verifies the lockfile SHA-256, and records the manifest's declared licence/licence-file and actual notice-like members without extracting or compiling code. The full locked workspace dependency set includes development and other-platform crates: it is a conservative set of source candidates, not proof of final executable linkage or a completed notices audit. The publisher independently verifies package identity, hashes, inventory and exact file set against Cargo.lock, and rejects older review artifacts without the new evidence. No publication is authorized by these checks alone.

The remaining historical linker command/cache provenance and actual release build feature selection cannot be inferred from the input recipes alone. Review the flagged crate notices, applicable static-library licensing obligations and separately retained artwork permissions before approving publication. No runtime functionality is modified or source release published.


## Post-merge evidence and uv executable dependency graph

[Main source-review run 47532943928](https://github.com/gavrd7/MakerVault/actions/runs/47532943928) succeeded on both versions at merge commit `29a2306b777be576b253530af4601d6ba4e4f5a6`. It checked 656/654 registry source packages, 12/13 upstream notice files, and generated artifacts of 936867345/935097338 bytes. The original filename-only notice flags numbered 29/23; neither count establishes a licence violation.

The exact uv [0.11.21](https://github.com/astral-sh/uv/blob/5aa65dd7ad0067a6b702bf490c8c2ffe25c50f39/scripts/cargo.sh) and [0.13.7](https://github.com/astral-sh/uv/blob/316c827e058c16b71d5c507a20729c2995a7bcce/scripts/cargo.sh) release build wrappers use cargo-auditable. The respective Linux release workflows select the GNU x86-64 target and use that wrapper. The new source review extracts the compressed `.dep-v0` section from each checksum-pinned official uv release, without launching the executable, and checks every embedded package identity against the exact lock and verified source inventory. It reports runtime/build/unlisted distinctions and samples possible notice declarations for filename flags. The official executable hash and raw metadata are retained for independent review. This metadata is stronger than a full-workspace Cargo.lock list but may include overapproximated build dependencies and does not prove final object-level linkage. Full lock sources are retained unchanged. Small separate evidence artifacts make the actual flags reviewable without downloading both large source archives.

Historical Orca C++ final linker commands/maps and dependency-cache provenance still cannot be inferred from the current reconstructed source. The existing evidence identifies the configured static inputs, shipped library matches and candidate source files; do not assert that LGPL relinking, reciprocal obligations or asset-specific artwork permission are satisfied just because automated checks pass. Original graphics remain unchanged pending permission. No source publication is authorized by this evidence step.


## Defined-symbol evidence from the distributed Orca executable

Source: [distribution audit run 47514232438](https://github.com/gavrd7/MakerVault/actions/runs/47514232438), artifact 15930472629, SHA-256 `48baff0ef0c8167e8eaebc41a2994230e3b1e4ed43006e973e156561e13bd3a8`. Downloaded and matched the Actions artifact digest before deriving this table.

| Version | Main executable SHA-256 | Defined regular-table symbols |
| --- | --- | ---: |
| 2.5.0 | `d010e146eba0582a3216bfec481c7b517d39b3573d958b1678af82377c88f66c` | 327131 |
| 2.5.3 | `253f9a7745f1d1f0c5bbafa4890f82e50961133367c1ce5e0cdf4ed8afb516f2` | 327968 |

| Dependency namespace/API pattern | 2.5.0 matches | 2.5.3 matches |
| --- | ---: | ---: |
| Boost | 19787 | 19797 |
| CGAL | 5962 | 5962 |
| Qhull | 707 | 707 |
| SolveSpace | 296 | 296 |
| TBB | 11110 | 11130 |
| OpenVDB | 13520 | 13520 |
| Blosc | 72 | 72 |
| OpenEXR/Imath | 0 | 0 |
| OCCT | 11517 | 11517 |
| Draco | 2439 | 2439 |
| OpenCV | 19406 | 19406 |
| GMP | 1624 | 1624 |
| MPFR | 97 | 97 |
| Eigen | 3868 | 3879 |
| Cereal | 978 | 978 |
| GLFW | 141 | 141 |
| NLopt | 154 | 154 |
| libnoise | 52 | 52 |
| CURL | 41 | 41 |
| wxWidgets | 19398 | 19454 |
| OpenSSL | 1868 | 1868 |
| JPEG | 148 | 148 |
| PNG | 18 | 18 |
| zlib | 9 | 9 |
| Assimp | 1940 | 1940 |
| DataChannel | 401 | 401 |
| usrsctp | 182 | 182 |
| libjuice | 45 | 45 |
| Expat | 0 | 10 |
| FFmpeg | 0 | 0 |
| CPython | 0 | 0 |

Both regular symbol tables are present. Counts are matches to API/namespace patterns, including application template instantiations; groups can overlap. These are defined symbols, not imported symbols or a final linker map. Zero matches are not proof of absence. The positive libnoise, GMP, MPFR, OCCT and CGAL patterns warrant explicit reciprocal/relinking review, rather than assuming these candidates were merely downloaded. The 2.5.3 Expat pattern differs from 2.5.0, consistent with separately documented source recipes/shared-library evidence.

Source archives for these candidates are already retained in the versioned reconstruction, with the applicable upstream recipe declarations. The historical final link commands/objects and exact build-cache inputs remain unavailable in the recorded logs and uploaded artifacts. A current rebuild can demonstrate workability or relinking with reconstructed sources but cannot establish historical object identity. Any complete-source approval must explicitly account for applicable LGPL/GPL exceptions and relinking, including whether source/build scripts suffice for the applicable terms or additional build artifacts are necessary. Refer to the exact component licences and [LGPL 2.1 section 6](https://www.gnu.org/licenses/old-licenses/lgpl-2.1.html), [LGPL 3 section 4](https://www.gnu.org/licenses/lgpl-3.0.html) as applicable; this record is evidence, not a legal determination.


## Verified uv embedded dependency results

[PR-head source review 47546316776](https://github.com/gavrd7/MakerVault/actions/runs/47546316776) succeeded on both versions at commit `fa24fe933127d4320ac0f9050906775690250532`. Both compact evidence artifacts were downloaded and checked against their Actions artifact digests and internal SHA256SUMS before review.

| Cargo-auditable format 1 evidence | Orca 2.5.0 (uv 0.11.21) | Orca 2.5.3 (uv 0.13.7) |
| --- | ---: | ---: |
| Embedded packages | 542 | 567 |
| Embedded registry packages | 476 | 481 |
| Embedded runtime registry packages | 441 | 446 |
| Original filename flags | 29 | 23 |
| Flags in embedded runtime graph | 7 | 9 |
| Flags in embedded build-only graph | 0 | 0 |
| Flags not listed in embedded graph | 22 | 14 |

The exact flagged runtime registry packages are below. These are manifest declarations, not independent licence determinations.

| Crate/version | Declared licence | 2.5.0 | 2.5.3 | Evidence/next step |
| --- | --- | --- | --- | --- |
| archive-trait 0.0.15 | MIT OR Apache-2.0 | — | Yes | Locate exact upstream notices |
| asn1-rs-impl 0.2.0 | MIT/Apache-2.0 | Yes | Yes | Locate exact upstream notices |
| axoupdater 0.10.0 / 0.10.2 | MIT OR Apache-2.0 | Yes | Yes | README declaration, locate exact notices |
| cyclonedx-bom-macros 0.1.0 | Apache-2.0 | Yes | — | Locate exact upstream notices |
| defmt-parser 1.0.0 | MIT OR Apache-2.0 | — | Yes | README declaration, locate exact notices |
| difflib 0.4.0 | MIT | Yes | Yes | Locate exact upstream notices |
| priority-queue 2.7.0 | LGPL-3.0-or-later OR MPL-2.0 | Yes | Yes | Both SPDX-named text files and source headers present in checksum-verified crate; inventory false negative; review applicable alternative terms |
| purl 0.1.6 | MIT | Yes | — | Locate exact upstream notices |
| seahash 4.1.0 | MIT | Yes | Yes | Locate exact upstream notices |
| tar-codec 0.0.15 | MIT OR Apache-2.0 | — | Yes | Locate exact upstream notices |
| tar-framing 0.0.15 | MIT OR Apache-2.0 | — | Yes | Locate exact upstream notices |

The source notice inventory now explicitly recognizes `LGPL-3.0-or-later.txt` and `MPL-2.0.txt`, found by the header-evidence scan in priority-queue 2.7.0. On identical source inputs this should reduce runtime filename flags to 6 and 8 respectively; fresh CI must confirm the result. The presence of a notice file does not by itself establish that applicable notice and distribution obligations have been met. Unlisted packages stay in the complete lock-source candidate set; metadata is not definitive proof of absence from the distribution. No changes to runtime or retained artwork, no publication authorization.


## Final supplemental notice collection and remaining approval boundary

The follow-up source review [47551675458](https://github.com/gavrd7/MakerVault/actions/runs/47551675458) passed both versions at `809a3c1c052e28de584a4d9b69256ecc2a49789e`: the corrected priority-queue recognition reduced embedded runtime filename flags to **6 and 8**, respectively. All 11 distinct still-flagged crate versions were independently downloaded and checked against the exact Cargo.lock checksums. Ten carry upstream Git commit records, including SeaHash. For nine of them the original root notices for asn1-rs-impl, both axoupdater releases, cyclonedx-bom-macros (including NOTICE), defmt-parser, purl and the three astral-codec crates are preserved from those commits. For difflib 0.4.0 the crate lacks a VCS record; the original manifest and all shipped source/test/example bytes match commit `f035fb8e656f27119e23eca9d5b996df14f3885e` (Cargo's normalized generated manifest excluded from this byte comparison). The associated MIT licence is preserved. SeaHash 4.1.0's recorded upstream commit `94b632aeac099031c373599313d5b5f0acbbaec0` contains no root licence file; its exact crate declares MIT, and Debian's [4.1.0-1 copyright record](https://sources.debian.org/data/main/r/rust-seahash/4.1.0-1/debian/copyright) supplies secondary attribution and licence text. The subsequent upstream history check below resolves the missing-original-licence evidence gap; the Debian copyright record remains separately identified. Both priority-queue alternative licence texts are retained directly from the checksum-matched crate.

The supplemental directory [manifest](../../docker/licenses/orca-dependency-notices/manifest.json) contains 18 uv notice files and 59 additional static-source notice/declaration files. The original static archive members are checked byte-for-byte during the source review and controlled publisher validation; both uv graphs must have evidence for all embedded runtime filename flags. The full Cargo.lock source candidate set and its notice inventory are retained. All three Docker image recipes include the supplemental notice directory; no engine executable, build flags or runtime code are modified. Historical images remain unchanged until a normal image build/release; the controlled source publisher is still manual and must not be run without explicit approval.

### Practical static linkage handoff

| Component | Evidence retained | Remaining release/compliance decision |
| --- | --- | --- |
| libnoise | Defined symbols in both shipped executables (52 matches each); pinned source header declares LGPL-2.1-or-later; source and build recipe; LGPL 2.1 licence elsewhere in review/archive | Confirm applicable terms and whether reconstructed source/build scripts permit relinking with modified libnoise; no original link objects/maps retained |
| OCCT | Defined symbols in both; pinned source, LGPL 2.1 and OCCT exception text | Assess the exact exception and modified-library/relinking requirements |
| GMP and MPFR | Defined symbols in both; exact hash-verified 6.3.0 and 4.2.2 source archives, original GPL/LGPL texts | Review which permitted licence alternative applies and whether corresponding source/relinking materials suffice |
| CGAL and SolveSpace | Defined symbols in both; pinned source and original notices, including CGAL licence options | Determine applicable component-level terms; no commercial licence is asserted |
| Other static candidates | Defined-symbol evidence, exact source recipes/candidates and supplemental notice files (including DataChannel and Git-pinned submodules) | Historical cache and final link provenance are not recoverable from retained logs alone |

The source reconstruction workflow and historical build recipes offer a concrete basis for an independent build/relinking assessment. A passing notice check, or a new non-identical build, cannot establish historical object identity. Under LGPL terms as applicable, any necessary relinking materials must be assessed against the actual distribution; see [LGPL 2.1 §6](https://www.gnu.org/licenses/old-licenses/lgpl-2.1.html) and [LGPL 3 §4](https://www.gnu.org/licenses/lgpl-3.0.html). This is a bounded technical handoff, not legal approval. Original graphics remain unchanged under the maintainer's subsequent descriptive-identification retention decision (see [artwork review](slicer-artwork-licence-review.md)); this is not a blanket rights grant. No source release is published.

### SeaHash upstream licence-only correction (6 December 2026)

The exact checksum-matched SeaHash 4.1.0 crate declares MIT and lists upstream authors ticki and Tom Almeida. Its recorded Git commit `94b632aeac099031c373599313d5b5f0acbbaec0` has an immediate successor, [3088c5c912b70b586d27bf553fbe964e025a2c89](https://gitlab.redox-os.org/redox-os/seahash/-/commit/3088c5c912b70b586d27bf553fbe964e025a2c89), titled "fix: add missing MIT license text". The GitLab commit and diff APIs confirm the sole change is a new LICENSE file: no source code, manifests or other files changed. The original text is packaged verbatim with SHA-256 `23f18e03dc49df91622fe2a76176497404e46ced8a715d9d2b67a7446571cca3` and Git blob `31aa79387f27e730e33d871925e152e35e428031`. The upstream text omits a named copyright line; retain the Debian 4.1.0-1 copyright record, consistent with the crate's author metadata, as separate attribution evidence. This resolves the missing upstream MIT text, without asserting the Debian copyright line originated upstream or claiming a legal certification.


### Independent build and modified-library relink experiment

The dedicated `Verify Orca static-library rebuild and relink` workflow performs a fresh isolated upstream release-target build for each exact version and original compatibility-patch revision, without restoring a dependency or binary cache. It captures a final application link map and SHA-256 inventory of installed static archives. The test compares the actual libnoise source member with the original recipe-pinned ZIP, adds a test-only volatile marker to the two coherent-noise functions (without changing their calculated values), rebuilds and installs the library from that modified source, and forces a new final application link. Both maps must show the libnoise object being linked; the original executable must lack the marker and the relinked executable must contain it, with changed archive and executable hashes. The evidence artifacts contain maps, build configuration, source patches and checksums, not executable binaries. No runtime source in MakerVault is modified.

This experiment tests the practical ability to rebuild and relink with a modified libnoise using the reconstructed source recipe. It does not establish the historical linker inputs, prove an offline build from the source-review archive alone, test modified versions of every other static dependency, or authorize distribution. The other dependencies' actual new-build linkage can be reviewed using the maps; component-specific licence and relinking obligations and the final source publication approval remain separate. Results must be inspected after the jobs complete; a queued workflow is not evidence of success.


### Completed rebuild and relink evidence (6 December 2026)

Both jobs in [run 47595898200](https://github.com/gavrd7/MakerVault/actions/runs/47595898200) passed at head `e0158ece47b1283d7fafe3563ed1c6ca2bdab739`, including the fail-closed source-member, baseline marker absence, modified archive and executable marker presence, and changed-hash gates in the reviewed script. Both evidence ZIPs were downloaded and independently SHA-256 checked:

| Version | Artifact ID | ZIP SHA-256 |
| --- | --- | --- |
| 2.5.0 | 15970316511 | `6e3af7f9e723f5ac7fb72b62afd54512c6cbd2b4418f4b8dc9d24f0025a21c7c` |
| 2.5.3 | 15970264381 | `abe186b1acc54b4117d245ba34217f394b443d0393bb41ff2bfca35d4f7109af` |

The artifacts expire on 20 December 2026. Both contain the pinned libnoise ZIP, independently checked against SHA-256 `96ffd6cc47898dd8147aab53d7d1b1911b507d9dbaecd5613ca2649468afd8b6`, the two-function marker patch, CMake caches, environment records, original compatibility patch, link maps and successful result record. No executable is included; marker presence/absence is verified by the successful CI script, not independently by inspecting executable bytes after download.

| Rebuilt output | Baseline SHA-256 | Modified/relinked SHA-256 |
| --- | --- | --- |
| libnoise (both versions) | `d3748ae5eb5f0b934142b9ef9ca469ba4e274de8bd14abc8a30aadfa76e85c73` | `1cccd2f2fe33e31cc0dbaa3bea5b3e76913126d552dab84ff1750d635246c276` |
| 2.5.0 application | `08eee707299fac294dda811ae40febe4d8cddf2111467f2d9e71f4bf36df9d70` | `ca41667b2a3557c846a4be1bb4415674b4f3614c201216b1e169db1a776eee2c` |
| 2.5.3 application | `1fd4f0771df4ec81cf6f930c0266c9f15c4d38f66ffd105bbd6ee74261d28cf7` | `0f15d90f2e7eca6bb5c321e49113b5d1fb09a5c43c1dc5684cc4be69ef0e57a3` |

All four maps were inspected. Each identifies the following distinct archive members in the archive-inclusion records (not symbol counts or counts of every section retained):

| Component | Included archive members in each map |
| --- | ---: |
| libnoise | 6 |
| OCCT (25 libTK archives) | 3852 |
| GMP | 169 |
| MPFR | 24 |
| Orca CGAL integration archive (liblibslic3r_cgal.a) | 5 |
| SolveSpace (libslvs.a) | 7 |

CGAL integration members are CutSurface, IntersectionPoints, MeshBoolean, MeshRepair and Triangulation; this is not a separate CGAL binary archive or a complete inventory of instantiated CGAL headers. In both versions the linked libnoise noisegen.cpp.o text section grows from 0x984 to 0x99c and gains a 0x69-byte rodata section after the test modification. This corroborates the successful final executable marker gate.

**Bounded technical outcome:** clean reconstructed release-target builds and modified-libnoise relinking are demonstrated for both versions. No modified-library test was performed for OCCT, GMP, MPFR, CGAL or SolveSpace. Their inclusion warrants the component-specific LGPL/GPL, exception and header-level licence decisions described above; no commercial licence or blanket clearance is asserted. The historical cache inputs, exact original linker commands and object identity remain unavailable; the experiment is not a byte-identical historical reproduction or an offline build from the review archive alone. The source publication decision remains explicitly separate and subject to approval. No runtime or artwork change or release publication is made by this evidence record. The expensive workflow and script are unchanged by this documentation-only update; retain the passing same-script run as evidence rather than restarting the experiment solely for this record.
