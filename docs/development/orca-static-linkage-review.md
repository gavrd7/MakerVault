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

## Release gate

Before labelling the archives **complete Corresponding Source** or distributing them as a compliance offer, compare the actual linker link maps/commands and packaged ELF symbols with these build outputs; identify which external packages were incorporated into the distributed binary; preserve their exact source, modifications, applicable notices and installation scripts. Retain version-specific evidence for both AppImages and inherited GHCR layers. Upstream build recipes and the verified source tarballs already collected remain useful, but these additional checks are not automatically satisfied by passing CI.

