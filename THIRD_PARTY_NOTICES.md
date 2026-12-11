# MakerVault third-party notices

MakerVault source code is licensed under the GNU Affero General Public License v3.0 or later (AGPL-3.0-or-later). This file describes material that is not relicensed under MakerVault's software licence.

## Runtime catalogue media

MakerVault can download and cache catalogue images at runtime. Those images remain subject to the licence and terms of their original source. MakerVault records provider, source page, author and licence metadata when available.

The default automatic image source is Wikimedia Commons. MakerVault v0.2.3 accepts automatic Commons results only when the reported licence is compatible with normal open redistribution: CC0/Public Domain, CC BY, or CC BY-SA. Creative Commons licences require attribution except CC0; ShareAlike material retains its ShareAlike obligations.

ESPBoards publishes its own pinout diagrams and board illustrations under CC BY-NC 4.0 with attribution requirements. Because that licence restricts commercial use, automatic ESPBoards image caching is disabled by default. A deployment that explicitly enables it is responsible for complying with ESPBoards' terms and preserving attribution.

No runtime-downloaded catalogue image is relicensed under AGPL merely because MakerVault caches or displays it.

## SpoolmanDB filament catalogue

MakerVault can query the public SpoolmanDB filament catalogue at runtime to help users create native filament-product records. SpoolmanDB is an independent project and its catalogue/software repository is distributed under the MIT License. Imported MakerVault records retain their SpoolmanDB source identifier, source URL and licence metadata.

MakerVault does not require SpoolmanDB to operate. Once imported, filament records are stored in MakerVault and remain available if the external catalogue is unavailable or disabled.

## OrcaSlicer printer catalogue

MakerVault can use the public OrcaSlicer printer profile manifests as an optional runtime source for 3D-printer manufacturer/model catalogue breadth. OrcaSlicer is an independent project distributed under the GNU Affero General Public License v3.0 (AGPL-3.0).

MakerVault reads OrcaSlicer's vendor and machine-model manifest names and stores source provenance on imported catalogue records. The hardware catalogue import does not copy process or filament presets; the separate slicer profile browser imports native printer, process and filament presets with their upstream source and version provenance. Existing populated MakerVault hardware specifications remain authoritative and are not overwritten by catalogue refreshes.

The upstream project is available from the OrcaSlicer/OrcaSlicer repository on GitHub. MakerVault remains usable when this source is unavailable or disabled.

## go2rtc camera compatibility relay

MakerVault bundles the go2rtc media relay (v1.9.14) for browser compatibility with Creality K2 WebRTC camera streams. go2rtc is an independent project distributed under the MIT License, Copyright (c) 2022 Alexey Khit. Its licence text is included in `/app/licenses/go2rtc-LICENSE` in the MakerVault container.

MakerVault uses a restricted go2rtc configuration: the management/media API and WebRTC listener remain on loopback, only the stream/WebRTC plus HLS/fMP4 paths required by MakerVault are enabled, and no go2rtc media port is published by Docker. The relay is used only for MakerVault-managed camera compatibility.

## User-provided media

Images and files uploaded by users remain subject to the rights and licences applicable to those files. Users are responsible for ensuring they have permission to upload, store and redistribute such material.

## Software dependencies

MakerVault is built with third-party open-source libraries and container images, including Django, django-allauth, Celery, Redis clients, Gunicorn, React, AG Grid Community, Vite, Three.js, hls.js (Apache-2.0), Pillow, Beautiful Soup and PostgreSQL/Redis container images. Each dependency remains under its own upstream licence. Consult the package metadata and upstream projects for the authoritative licence text and notices.

## Attribution in the application

Open **About → Media attribution** in a running MakerVault instance to see the third-party image records actually cached by that installation.

This notice is informational and is not a substitute for the licence terms of any third-party work.


## Openverse

MakerVault can use the Openverse API as a discovery index for openly licensed catalogue images. Openverse does not become the owner or licence issuer of the indexed media. MakerVault retains the upstream creator, landing/source page and reported licence metadata and only automatically accepts CC0/Public Domain, CC BY and CC BY-SA licence families.

Users should follow the attribution and ShareAlike requirements of the original work. MakerVault does not relicense runtime-downloaded Openverse media under the MakerVault software licence.

## Independent slicer engines and native profile sources

MakerVault acknowledges the developers and contributors of Slic3r, PrusaSlicer, Bambu Studio, OrcaSlicer and their downstream projects. The following are independent projects; their software and resources retain their applicable licences and copyright notices.

| Engine | Upstream project and licence | Distribution |
| --- | --- | --- |
| OrcaSlicer | [AGPL-3.0](https://github.com/OrcaSlicer/OrcaSlicer/blob/40ecc66f78ed72dc368e0c1ebe40d77f00cc8a19/LICENSE.txt) | MakerVault distributes reviewed modified 2.5.0 and 2.5.3 builds; see [source and build information](https://github.com/gavrd7/MakerVault/blob/main/docs/development/orca-corresponding-source.md). |
| Creality Print | [AGPL-3.0](https://github.com/CrealityOfficial/CrealityPrint/blob/6262848e302b8c0d593f2b341cd01310aa2f58a1/LICENSE.txt) | Upstream-direct downloads |
| Bambu Studio | [AGPL-3.0](https://github.com/bambulab/BambuStudio/blob/23a33758933e712c6041e1f8f135f7d6b50004aa/LICENSE) | Upstream-direct downloads |
| PrusaSlicer | [AGPL-3.0](https://github.com/prusa3d/PrusaSlicer/blob/version_2.9.7/LICENSE) | Publisher-signed Flathub application and matching runtime |
| Snapmaker Orca | [AGPL-3.0](https://github.com/Snapmaker/OrcaSlicer/blob/v2.4.1/LICENSE.txt) | Upstream-direct downloads |
| ElegooSlicer | [AGPL-3.0](https://github.com/elegooofficial/ElegooSlicer/blob/v1.5.3.5/LICENSE.txt) | Upstream-direct downloads |
| Anycubic Slicer Next | [AGPL-3.0](https://github.com/ANYCUBIC-3D/AnycubicSlicerNext/blob/main/LICENSE.txt) | Official signed Linux AMD64 package downloaded from UltiMaker; the runtime is not bundled in MakerVault images |
| UltiMaker Cura | [LGPL-3.0](https://github.com/Ultimaker/Cura/blob/main/LICENSE); [CuraEngine AGPL](https://github.com/Ultimaker/CuraEngine/blob/main/LICENSE) | Official signed Linux AMD64 package downloaded from UltiMaker; the runtime is not bundled in MakerVault images |

The upstream code licences above do not automatically determine the terms of every logo, font, proprietary extension or packaged dependency. Imported native profiles retain their original source and version; their upstream notices and asset-specific terms continue to apply. Local extraction of user-requested official downloads is distinct from MakerVault publishing a binary. The modified Orca AppImages and the GHCR layers containing them are redistribution.

## Bundled dependencies in MakerVault-reviewed Orca AppImages

The redistributed reviewed Orca 2.5.0 and 2.5.3 AppImages contain third-party runtime libraries and a Python distribution in addition to OrcaSlicer itself. The exact [binary inventories](https://github.com/gavrd7/MakerVault/blob/main/docs/development/orca-distributed-binary-audit.md) identify copies of FFmpeg libraries, CPython, pip, SQLite, zlib, bzip2, liblzma, ncurses and related components. The upstream build recipes for *both* reviewed Orca revisions pin [FFmpeg n7.0.3](https://github.com/FFmpeg/FFmpeg/tree/n7.0.3) and [CPython 3.12.13](https://github.com/python/cpython/tree/v3.12.13); those source candidates and their published SHA-256 checksums are included in MakerVault's source review archives. The binary audit alone does not prove the exact compilation provenance of every copied library.

FFmpeg's [licensing statement](https://github.com/FFmpeg/FFmpeg/blob/n7.0.3/LICENSE.md) describes LGPL-2.1-or-later for its default configuration, with optional components that may trigger GPL requirements. Its [LGPL licence](https://github.com/FFmpeg/FFmpeg/blob/n7.0.3/COPYING.LGPLv2.1) and [GPL licence](https://github.com/FFmpeg/FFmpeg/blob/n7.0.3/COPYING.GPLv2) remain applicable as appropriate. The upstream Orca Linux recipe requests shared FFmpeg libraries without explicitly enabling GPL components, but the exact shipped build configuration still needs independent confirmation; this notice does **not** categorically certify the binary as LGPL-only. CPython remains subject to the [Python Software Foundation licence and historical notices](https://github.com/python/cpython/blob/v3.12.13/LICENSE). Other shipped components retain their respective terms and full notice requirements.

Unmodified full upstream texts are also packaged with the MakerVault application and slicer images: `docker/licenses/ffmpeg-7.0.3-LICENSE.md`, `docker/licenses/ffmpeg-7.0.3-COPYING.LGPLv2.1`, `docker/licenses/ffmpeg-7.0.3-COPYING.GPLv2`, and `docker/licenses/python-3.12.13-LICENSE`. The [licence packaging check](https://github.com/gavrd7/MakerVault/blob/main/scripts/check_slicer_license_assets.py) verifies their exact upstream Git blob identities and their inclusion in the three image build recipes. These files supplement, rather than replace, other applicable bundled-component notices.

The 2.5.0 and 2.5.3 binary audits also established byte-identical copies of Ubuntu 24.04 runtime libraries, with their exact source package versions (rather than merely their SONAMEs):

| Packaged library group | Matched Ubuntu source package | Exact source package version |
| --- | --- | --- |
| bzip2 (`libbz2`) | [bzip2](https://launchpad.net/ubuntu/+source/bzip2/1.0.8-5.1ubuntu0.1) | `1.0.8-5.1ubuntu0.1` |
| XZ (`liblzma`) | [xz-utils](https://launchpad.net/ubuntu/+source/xz-utils/5.6.1+really5.4.5-1ubuntu0.4) | `5.6.1+really5.4.5-1ubuntu0.4` |
| ncurses (`libncursesw`, `libpanelw`, `libtinfo`) | [ncurses](https://launchpad.net/ubuntu/+source/ncurses/6.4+20240113-1ubuntu2.2) | `6.4+20240113-1ubuntu2.2` |
| zlib (`libz`) | [zlib](https://launchpad.net/ubuntu/+source/zlib/1:1.3.dfsg-3.1ubuntu2.3) | `1:1.3.dfsg-3.1ubuntu2.3` |
| SQLite (`libsqlite3`, 2.5.3 only) | [sqlite3](https://launchpad.net/ubuntu/+source/sqlite3/3.45.1-1ubuntu2.11) | `3.45.1-1ubuntu2.11` |

The version-specific review archives preserve the Ubuntu source packages and their original `debian/copyright` notices. The initial host comparison did not match the 2.5.0 SQLite or Expat libraries; later byte comparisons identified both historical packages as described below. This binary evidence does not independently establish all statically linked source or reciprocal licence obligations.

For the historical Orca **2.5.0** AppImage, [binary audit run 47465277515](https://github.com/gavrd7/MakerVault/actions/runs/47465277515) established byte-identical packaged copies of Ubuntu `libsqlite3-0 3.45.1-1ubuntu2.9` ([SQLite source](https://launchpad.net/ubuntu/+source/sqlite3/3.45.1-1ubuntu2.9)) and `libexpat1 2.6.1-2ubuntu0.6` ([Expat source](https://launchpad.net/ubuntu/+source/expat/2.6.1-2ubuntu0.6)). These libraries retain the applicable original upstream and Ubuntu packaging licences and notices. Their exact historical source packages and `debian/copyright` records are included by the version-specific source review workflow; source archive CI and complete dependency correspondence still need independent verification.

The reviewed AppImages also include **pip 25.0.1** with vendored Python modules. The shipped pip distribution has its own licence file and vendor manifest. The source-review archives additionally include the [pip 25.0.1 source distribution](https://pypi.org/project/pip/25.0.1/) with PyPI-verified SHA-256 `88f96547ea48b940a3a385494e181e29fb8637898f88d88737c5049780f196ea` (publisher attestation available on PyPI). Pip's project licence is MIT; individual vendored components continue under their applicable notices. This is source and notice evidence, not a blanket assertion that every embedded dependency has been cleared.

### Pinned Orca static-library licence texts

The original 2.5.3 build configuration selects static-library inputs. MakerVault preserves **byte-identical upstream copyright/licence texts** for these source revisions in all three image recipes, in addition to the upstream source archives:

| Original component and revision | Preserved upstream notice |
| --- | --- |
| [OpenSSL 1.1.1w](https://github.com/openssl/openssl/tree/OpenSSL_1_1_1w) | `docker/licenses/orca-openssl-1.1.1w-LICENSE` (original OpenSSL/SSLeay licence text) |
| [libjpeg-turbo 3.2.0](https://github.com/libjpeg-turbo/libjpeg-turbo/tree/3.2.0) | `docker/licenses/orca-libjpeg-turbo-3.2.0-LICENSE.md` and `docker/licenses/orca-libjpeg-turbo-3.2.0-README.ijg` |
| [libpng 1.6.59](https://github.com/pnggroup/libpng/tree/v1.6.59) | `docker/licenses/orca-libpng-1.6.59-LICENSE` |
| [zlib 1.2.13](https://github.com/madler/zlib/tree/v1.2.13) | `docker/licenses/orca-zlib-1.2.13-LICENSE` |
| [Orca-deps-wxWidgets](https://github.com/OrcaSlicer/Orca-deps-wxWidgets/tree/b44c39c100975a0ac0e46f937aa3f3eae5e18631) at commit `b44c39c` | `docker/licenses/orca-wxwidgets-b44c39c-LICENCE` (wxWindows Library Licence) |

The licence texts are preserved verbatim from the identified revision and verified against upstream Git blobs by CI. Inclusion of these notices is not a finding that every built static archive was incorporated into the distributed program, nor proof that all remaining source and reciprocal requirements are complete. See [static dependency evidence](https://github.com/gavrd7/MakerVault/blob/main/docs/development/orca-static-linkage-review.md).

The reconstructed Orca source tree and selected dependency source candidates are **not** yet a complete corresponding-source compliance certification. See the [source audit](https://github.com/gavrd7/MakerVault/blob/main/docs/development/orca-corresponding-source.md) for the exact binary identities and remaining checks.

## Optional slicer engine logos

The following original engine artwork is bundled locally in the MakerVault frontend and displayed solely to identify independently developed slicer engines:

- `frontend/public/slicer-engines/orcaslicer.svg` — copied from [OrcaSlicer/OrcaSlicer, resources/images/OrcaSlicer.svg](https://github.com/OrcaSlicer/OrcaSlicer/blob/main/resources/images/OrcaSlicer.svg). The upstream project's source licence is AGPL-3.0. The exact [upstream README](https://github.com/OrcaSlicer/OrcaSlicer/blob/40ecc66f78ed72dc368e0c1ebe40d77f00cc8a19/README.md) credits Justin Levine as the logo designer.
- `frontend/public/slicer-engines/crealityprint.svg` — copied from [CrealityOfficial/CrealityPrint, resources/images/CrealityPrint.svg, v7.3.0](https://github.com/CrealityOfficial/CrealityPrint/blob/v7.3.0/resources/images/CrealityPrint.svg). The upstream project's source licence is AGPL-3.0.

OrcaSlicer and Creality Print names and logos identify their respective upstream products. They are not MakerVault marks, and their inclusion does not imply endorsement, sponsorship or a verified engine installation. These files retain their upstream rights and attribution; no ownership or trademark rights are asserted.


## Bundled fonts and build-plate artwork

The slicer font assets are accompanied by the MAGENTA font licence in `frontend/src/assets/slicer-fonts/LICENSE`; preserve this text with redistributed typefaces. The Creality K1/K2 starter bed textures originate from OrcaSlicer v2.4.2; see [bed asset provenance](https://github.com/gavrd7/MakerVault/blob/main/frontend/public/slicer-bed-art/README.md). Native cached bed assets retain their original source and rights. MakerVault's own artwork is separate.

The bundled Orca, Creality and Prusa engine icon Git blobs match their respective upstream files at Orca commit `40ecc66f78ed72dc368e0c1ebe40d77f00cc8a19`, Creality `v7.3.0` and Prusa `version_2.9.7`. This confirms provenance, not a blanket trademark permission. Bambu Studio's bundled icon matches [splash_logo.svg](https://github.com/bambulab/BambuStudio/blob/23a33758933e712c6041e1f8f135f7d6b50004aa/resources/images/splash_logo.svg) and Snapmaker Orca's matches [splash_app_icon.svg](https://github.com/Snapmaker/OrcaSlicer/blob/v2.4.1/resources/images/splash_app_icon.svg) byte-for-byte. Cura's bundled icon matches the upstream [cura-icon.svg](https://github.com/Ultimaker/Cura/blob/main/packaging/icons/cura-icon.svg) after removing the local attribution comment. The bundled Elegoo icon matches [studio_logo.svg](https://github.com/elegooofficial/ElegooSlicer/blob/3f1042e9e44c4ad10a721d7c9432c8fe15205202/resources/images/studio_logo.svg) at v1.5.3.5 after removing the local attribution comment and upstream XML declaration (ignoring outer whitespace). The Anycubic icon embeds the exact PNG bytes of [AnycubicSlicer.png](https://github.com/ANYCUBIC-3D/AnycubicSlicerNext/blob/6103ed8b511609658d00d0538cc7f0609cdb57da/resources/images/AnycubicSlicer.png) in an SVG wrapper. These comparisons establish artwork provenance, not separate trademark or redistribution permission; asset-specific terms remain under review.

### Bundled Astral uv helper

The original MakerVault Orca AppImages include Astral's uv executable under `resources/tools/uv/uv`. The pinned upstream recipes specify [uv 0.11.21](https://github.com/astral-sh/uv/tree/5aa65dd7ad0067a6b702bf490c8c2ffe25c50f39) for Orca 2.5.0 and [uv 0.13.7](https://github.com/astral-sh/uv/tree/316c827e058c16b71d5c507a20729c2995a7bcce) for 2.5.3. The identical upstream MIT and Apache 2.0 licence texts are included verbatim as `docker/licenses/orca-uv-LICENSE-MIT` and `docker/licenses/orca-uv-LICENSE-APACHE`. The binary/source review separately verifies release-byte correspondence and records exact source and Cargo.lock. Transitive dependency notices remain under review.

### Additional Orca static-source notice evidence

The [Blosc fork's original notice](https://github.com/tamasmeszaros/c-blosc/blob/v1.17.0_tm/LICENSES/BLOSC.txt) is preserved verbatim as `docker/licenses/orca-blosc-1.17.0-LICENSE` in the application and slicer image build recipes. The recipe-pinned libnoise source header identifies LGPL-2.1-or-later, while wxInspector's README declares the wxWindows licence. Both original declaration files are retained and checked in the source-review candidates; neither establishes that all applicable notices or reciprocal static-linkage obligations are satisfied. The uv review also collects checksum-verified Cargo.lock registry source candidates and inventories their declared licences and notice members. See [static-dependency evidence](docs/development/orca-static-linkage-review.md) for exact identities and limitations.

### Supplemental Orca dependency notices

The original licence and notice files collected for the audited static source candidates and the flagged embedded uv registry dependencies are distributed in [`docker/licenses/orca-dependency-notices/`](docker/licenses/orca-dependency-notices/manifest.json), also available under the image's licence directory. The manifest records each file's source identity and SHA-256. Both reviewed uv versions share some dependencies, and the directory conservatively includes notices for both Orca builds. SeaHash 4.1.0 declares MIT in the checksum-matched crate. Its exact upstream Git revision lacked a standalone licence file; the [immediate successor](https://gitlab.redox-os.org/redox-os/seahash/-/commit/3088c5c912b70b586d27bf553fbe964e025a2c89) adds the missing MIT text and changes no source file. That original text is now retained, together with the version-matched Debian copyright attribution record. The static source candidates and these notices do not establish complete historical binary linkage or final source-compliance approval.
