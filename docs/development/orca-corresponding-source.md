# MakerVault reviewed OrcaSlicer source and build information

OrcaSlicer is an independent AGPL-3.0 project. MakerVault's compatibility builds modify only the upper bound of `retraction_distances_when_cut` in `src/libslic3r/PrintConfig.cpp`, from 18 to 30 mm; the original profiles and other validation remain intact.

| Binary | Exact upstream source | SHA-256 |
| --- | --- | --- |
| 2.5.0-mv1 | [40ecc66f78ed72dc368e0c1ebe40d77f00cc8a19](https://github.com/OrcaSlicer/OrcaSlicer/tree/40ecc66f78ed72dc368e0c1ebe40d77f00cc8a19) | `b30b0ae933e653692cf85a493287a949215ae4c14d547a00203d16dfcadb8054` |
| 2.5.3-mv1 | [40c05129f566f3aef354ef4f9a6b3761fc678365](https://github.com/OrcaSlicer/OrcaSlicer/tree/40c05129f566f3aef354ef4f9a6b3761fc678365) | `ca5d61cafa9a640856797b35235ec774e2c6c03493de8e2ec48a4c28ee83d38b` |
| 2.5.4-mv1 | [74449c731fb5ebcbb13dd950aa2016feef83a76c](https://github.com/OrcaSlicer/OrcaSlicer/tree/74449c731fb5ebcbb13dd950aa2016feef83a76c) | `1e4c69aa2f3a18b601a289616df93a996cc863535896d54d0d750ab98c21555f` |

## Source modifications and build

- [2.5.0 patch script](../../scripts/orca_compatibility_patch.py), [build workflow at original run revision](https://github.com/gavrd7/MakerVault/blob/6f13b5cacf41795e0da20a790680e9269fffad5c/.github/workflows/orca-reviewed-compatibility.yml), [successful run](https://github.com/gavrd7/MakerVault/actions/runs/43789319270). The workflow explicitly checked out a separate tooling branch; the original job log confirms tooling checkout `8f08e4556951cbc62a693cf04692c036d9499abe`. The [exact patch script](https://github.com/gavrd7/MakerVault/blob/8f08e4556951cbc62a693cf04692c036d9499abe/scripts/orca_compatibility_patch.py) has the same Git blob as the current script.
- [2.5.3 patch script at original run revision](https://github.com/gavrd7/MakerVault/blob/242478fb2178c25bc4a88c688cc7ef396c786dfe/scripts/orca_253_compatibility_patch.py), [build workflow](https://github.com/gavrd7/MakerVault/blob/242478fb2178c25bc4a88c688cc7ef396c786dfe/.github/workflows/orca-253-reviewed-compatibility.yml), [successful run](https://github.com/gavrd7/MakerVault/actions/runs/46809657946).
- [2.5.4 patch](../../scripts/orca-release-manifests/2.5.4-mv1.patch), [original build and K1/K2 checks](https://github.com/gavrd7/MakerVault/actions/runs/49552136120), and [source supplement verification](https://github.com/gavrd7/MakerVault/actions/runs/49693626320).
- On Ubuntu 24.04, check out the exact upstream commit, apply the matching patch script to a clean checkout, then run upstream `./build_linux.sh -g -r -j 2 -d` followed by `./build_linux.sh -g -r -j 2 -si`. The upstream source contains the dependency and packaging recipes; see the original workflow for validation and staging details. This describes source reconstruction, not a promise of bit-for-bit reproducible builds.
- [2.5.0 worker packaging workflow](../../.github/workflows/publish-orca-worker.yml), [bundle Dockerfile](../../slicer_worker/Dockerfile.bundle), [combined Dockerfile](../../slicer_worker/Dockerfile.generic), [2.5.3 publication workflow](../../.github/workflows/publish-orca-253-reviewed.yml).

## Distribution and durable source

The combined GHCR image inherits the reviewed 2.5.0 AppImage and extracted runtime from `ghcr.io/gavrd7/makervault-slicer-orca@sha256:7f12df990d059d6a5e889c3cff6ebacd3a7c627fee28ff75e8696bee9c3423f4`. The 2.5.3 AppImage is published at [orcaslicer-2.5.3-mv1](https://github.com/gavrd7/MakerVault/releases/tag/orcaslicer-2.5.3-mv1).

The [published 2.5.4-mv1 engine release](https://github.com/gavrd7/MakerVault/releases/tag/orcaslicer-2.5.4-mv1) pairs the AppImage with the original source archive, supplemental runtime sources and notices, and `SHA256SUMS`. The [publication run](https://github.com/gavrd7/MakerVault/actions/runs/49696617083) verified public copies of all four files. Selecting this downloadable version does not replace the bundled default or remove rollback versions.

The exact source links and patch scripts above are a source reconstruction record. They do not by themselves certify complete Corresponding Source availability. Before redistribution, provide durable downloadable source for each build, including required build/install scripts, non-system dependencies and applicable notices. Do not rely on expiring CI artifacts. Preserve source availability for older distributed binaries as well. See [AGPL section 6](https://www.gnu.org/licenses/agpl-3.0.html#section6) and the [licensing audit](slicer-licensing-audit.md).

## Source archive verification and publication

The source reconstruction workflow [passed for both versions](https://github.com/gavrd7/MakerVault/actions/runs/47428552255). It checks out the recorded upstream, tooling and workflow revisions, includes recursive submodules, applies the original patch, and emits checksummed archives. The artifacts expire; they are not a permanent source offer.

The [source publication workflow](../../.github/workflows/orca-source-publish.yml) provides a controlled source-only release after review. Run source review on main, inspect the dependency-source and notice inventory, record a public review, and then dispatch publication. Verify unauthenticated downloads and checksums before recording the durable release URL here. This does not change the existing binary release or GHCR image.


## How the reviewed source will be published

**Publication is not automatic on every MakerVault app release.** The publishing workflow is a maintainer-approved, source-only action and never rebuilds or changes installed engine binaries.

1. Complete the dependency/linkage and artwork/notice audit for both existing binaries and the inherited 2.5.0 GHCR image. Record a publicly accessible approval/review note. A passing archive-generation check alone does not constitute approval.
2. Merge the reviewed licensing/source workflow into `main` when its PR acceptance requirements are met. On `main`, dispatch **Review Orca source archives** and verify both matrix jobs succeeded. Record that review run's numeric ID.
3. From GitHub **Actions → Publish reviewed Orca source archives → Run workflow**, choose `main`, enter `PUBLISH-REVIEWED-ORCA-SOURCE`, the successful `main` review run ID and the public GitHub review-record URL. Only the maintainer-approved job has release-write permission; the explicit confirmation and `main` guard must both pass.
4. The publisher verifies the run identity, source archive checksums, both exact upstream and distributed-binary identities, source/notice manifests, pinned FFmpeg/CPython/pip/static-dependency sources, and all pinned Ubuntu distro sources. It refuses to replace an existing source release.
5. It creates **`orca-reviewed-source-mv1`**, a dedicated **source-only** GitHub release containing separate `orca-2.5.0-mv1-source-review.tar.gz` and `orca-2.5.3-mv1-source-review.tar.gz` assets with their respective `.sha256` files. It verifies both archives again from unauthenticated GitHub release download URLs before updating the existing 2.5.3 binary release notes.
6. Confirm the release remains public and reachable without login; preserve the release and its downloadable source for existing 2.5.0 GHCR recipients as well as 2.5.3 users. Link the source release from this document, the binary release and any runtime/engine distribution guidance. For subsequent modified binaries, repeat the audit with their exact corresponding source and **a new** immutable source-release identity; do not overwrite these historical assets.

After successful publication the intended source page is
`https://github.com/gavrd7/MakerVault/releases/tag/orca-reviewed-source-mv1`.
**That is a planned URL until the release is actually published.** Do not present it as available, or say that a temporary GitHub Actions artifact satisfies source availability. The user-facing engine installer continues obtaining the separately approved native binaries; source downloads are optional for normal installation.

## Distributed binary dependency inventory

The [binary distribution audit](../../.github/workflows/orca-binary-dependency-audit.yml) checks the actual 2.5.0 AppImage inherited from the immutable GHCR worker image and the separately released 2.5.3 AppImage against their recorded SHA-256 digests. It extracts each AppImage and records shipped paths, shared-library candidates, licence/notice candidates and file checksums. This avoids conflating source-tree dependencies with libraries distributed in the executable.

Review the workflow artifact alongside the source archive's dependency recipes and licence inventory. The binary scan cannot discover all statically linked code or decide system-library exceptions by itself, and is not a complete corresponding-source determination. No binary or image is rebuilt by the audit.

## Historical Orca 2.5.0 system-library source identities

The exact shipped SQLite and Expat library bytes have now been identified against immutable historical Ubuntu packages in [binary audit run 47465277515](https://github.com/gavrd7/MakerVault/actions/runs/47465277515). Unlike the initial 2.5.0 build-cache inference, this is direct binary correspondence:

- `libsqlite3.so.0.8.6`: Ubuntu source [sqlite3 3.45.1-1ubuntu2.9](https://launchpad.net/ubuntu/+source/sqlite3/3.45.1-1ubuntu2.9); matching downloaded binary package SHA-256 `e04c9d3cf7d0fc4d63332bea2395280550a0b5daef35d19c3c079fc2e96a92e5`.
- `libexpat.so.1.9.1`: Ubuntu source [expat 2.6.1-2ubuntu0.6](https://launchpad.net/ubuntu/+source/expat/2.6.1-2ubuntu0.6); matching downloaded binary package SHA-256 `494b8e672f722130c6bca6a7bc4cc31a43ca891a31d60d868bfdd699a3c20b13`.

The source-review workflow downloads those historical source files and packages their original Ubuntu copyright notices for 2.5.0. The 2.5.3 review separately includes SQLite `3.45.1-1ubuntu2.11`. Do not substitute the 2.5.3 source for the 2.5.0 binary. All source archives and packaged notices must still pass the latest CI before publication, and byte matching these two shared libraries does not establish full static dependency correspondence.

The original 2.5.3 build **created 142 distinct static archives** across Boost, Open CASCADE, wxWidgets, geometry, graphics, networking and other dependencies. Their creation does not prove every archive was linked into the final executable, but the static-linkage review must be performed before calling the source archive complete. See the [original-build static-library evidence and release gate](orca-static-linkage-review.md).

## Dependency-source review

The upstream 2.5.3 tree contains separate dependency recipes under [deps](https://github.com/OrcaSlicer/OrcaSlicer/tree/40c05129f566f3aef354ef4f9a6b3761fc678365/deps), including Boost, CGAL, OpenSSL, FFmpeg, wxWidgets, OpenVDB, and other components. The source archive includes these recipes but does not necessarily include the fetched source payloads. Review both versions' Linux dependency recipes, the actual shipped AppImage contents, the dependency cache identities, and any required source or notices for bundled non-system libraries; do not assume all build dependencies are shipped or that all shipped libraries are system libraries. Preserve required source payloads and their licence notices under durable links, recording version and digest. Publication of the reconstruction archive alone does not complete this review.
