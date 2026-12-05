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

