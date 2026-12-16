#!/usr/bin/env bash
# Complete the review inputs for the existing exact build, without rebuilding
# or modifying its AppImage or original source archive. Run on Ubuntu 24.04.
set -euo pipefail
root="$PWD"
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
tree="$work/source"
mkdir -p "$tree"/{ubuntu,uv,evidence} supplement-output supplement-evidence
binary=1e4c69aa2f3a18b601a289616df93a996cc863535896d54d0d750ab98c21555f
source=be5775a190060b98ee2f5af72bd70b745a1071ccdba9e214e4563bd5fc97f90b
printf '%s  %s\n' \
  "$binary" candidate/OrcaSlicer_Linux_V2.5.4_MakerVault.AppImage \
  "$source" candidate/orca-2.5.4-mv1-source.tar.gz | sha256sum --check
tar -xOf candidate/orca-2.5.4-mv1-source.tar.gz ./build/runtime-files.sha256 > "$tree/evidence/runtime-files.sha256"
tar -xOf candidate/orca-2.5.4-mv1-source.tar.gz ./build/identity.json > "$tree/evidence/candidate-identity.json"
tar -xOf candidate/orca-2.5.4-mv1-source.tar.gz ./build/acceptance.log > "$tree/evidence/native-acceptance.log"
{
  printf 'candidate_run=49552136120\nbinary_sha256=%s\noriginal_source_sha256=%s\n' "$binary" "$source"
  printf 'upstream=74449c731fb5ebcbb13dd950aa2016feef83a76c\n'
} > "$tree/evidence/supplement-identity.txt"
printf 'appimage-path\tsha256\tubuntu-binary\tubuntu-source\n' > "$tree/evidence/ubuntu-runtime.tsv"
# Ubuntu's signed package indexes bind these package versions and source files.
sudo sed -i -E 's/^Types: deb$/Types: deb deb-src/' /etc/apt/sources.list.d/ubuntu.sources
sudo apt-get -o Acquire::Retries=3 update -qq
sudo apt-get install -y --no-install-recommends devscripts
record_runtime() {
  local package="$1" package_source="$2" version="$3" file="$4"
  local path="./lib/orca-runtime/$file" fetched
  mkdir "$work/$package"
  (
    cd "$work/$package"
    if ! apt-get download "$package:amd64=$version"; then
      # SQLite .12 may have left the current signed indexes. Both the original
      # Ubuntu package and its source descriptor were independently pinned.
      test "$package=$version" = 'libsqlite3-0=3.45.1-1ubuntu2.12'
      curl -fLsS --retry 3 --max-time 300 \
        https://security.ubuntu.com/ubuntu/pool/main/s/sqlite3/libsqlite3-0_3.45.1-1ubuntu2.12_amd64.deb \
        -o sqlite.deb
      printf '%s  sqlite.deb\n' 37f8c86a04ede6f07344b78c1d8f49c5af06ceafd74f92f35e9db9275bef9ea4 | sha256sum --check
    fi
    local debs=(*.deb)
    test "${#debs[@]}" = 1
    test "$(dpkg-deb -f "${debs[0]}" Package)" = "$package"
    test "$(dpkg-deb -f "${debs[0]}" Version)" = "$version"
    dpkg-deb -x "${debs[0]}" data
    fetched=$(find data -name "$file" -type f)
    test -f "$fetched"
    matched=$(sha256sum "$fetched" | cut -d ' ' -f1)
    grep -Fx "$matched  $path" "$tree/evidence/runtime-files.sha256"
    printf '%s\t%s\t%s=%s\t%s=%s\n' "$path" "$matched" "$package" "$version" "$package_source" "$version" >> "$tree/evidence/ubuntu-runtime.tsv"
  )
}
record_runtime libbz2-1.0 bzip2 1.0.8-5.1ubuntu0.1 libbz2.so.1.0.4
record_runtime liblzma5 xz-utils 5.6.1+really5.4.5-1ubuntu0.4 liblzma.so.5.4.5
record_runtime libncursesw6 ncurses 6.4+20240113-1ubuntu2.2 libncursesw.so.6.4
# libncursesw6 also contains the wide panel library.
rm -r "$work/libncursesw6"
record_runtime libncursesw6 ncurses 6.4+20240113-1ubuntu2.2 libpanelw.so.6.4
record_runtime libtinfo6 ncurses 6.4+20240113-1ubuntu2.2 libtinfo.so.6.4
record_runtime zlib1g zlib 1:1.3.dfsg-3.1ubuntu2.3 libz.so.1.3
record_runtime libsqlite3-0 sqlite3 3.45.1-1ubuntu2.12 libsqlite3.so.0.8.6

(
  cd "$tree/ubuntu"
  for spec in bzip2=1.0.8-5.1ubuntu0.1 xz-utils=5.6.1+really5.4.5-1ubuntu0.4 \
    ncurses=6.4+20240113-1ubuntu2.2 zlib=1:1.3.dfsg-3.1ubuntu2.3 libspnav=1.1-2; do
    apt-get source --download-only "$spec"
  done
  if ! apt-get source --download-only sqlite3=3.45.1-1ubuntu2.12; then
    base=sqlite3_3.45.1-1ubuntu2.12.dsc
    url="https://security.ubuntu.com/ubuntu/pool/main/s/sqlite3/$base"
    curl -fLsS --retry 3 --max-time 300 "$url" -o "$base"
    printf '%s  %s\n' 2368527c8f807778206d7862400e8c45521c7a6ba912af910da08b45d39b1274 "$base" | sha256sum --check
    dget -u --download-only "$url"
    printf '%s  %s\n' 2368527c8f807778206d7862400e8c45521c7a6ba912af910da08b45d39b1274 "$base" | sha256sum --check
  fi
  printf '%s  %s\n' d93a655f4183dfb38b404a14d147f3473d5377c4aabb9e8e4e39891051f02460 libspnav_1.1-2.dsc | sha256sum --check
  mkdir notices
  for descriptor in *.dsc; do
    dpkg-source -x "$descriptor" "$work/unpacked"
    cp "$work/unpacked/debian/copyright" "notices/${descriptor%.dsc}.copyright"
    rm -r "$work/unpacked"
  done
)
printf '%s\n' 'libspnav 1.1-2 is the build-log package and static link input. The original build did not record a hash for the installed /usr/lib/libspnav.a.' > "$tree/evidence/static-source.txt"

uv_version=0.13.7
uv_commit=316c827e058c16b71d5c507a20729c2995a7bcce
uv_archive_sha=c5221ff41b7892bfc223543883600125f6a47fe845093e0f5bdff4f359196d83
git clone --quiet --depth 1 --branch "$uv_version" https://github.com/astral-sh/uv.git "$work/uv"
test "$(git -C "$work/uv" rev-parse HEAD)" = "$uv_commit"
test "$(git hash-object "$work/uv/Cargo.lock")" = 8fb832a352695afad8c015fac044df3b84efffc5
git -C "$work/uv" archive --prefix="uv-$uv_version/" HEAD | gzip -n > "$tree/uv/uv-source.tar.gz"
cp "$work/uv"/{Cargo.lock,LICENSE-MIT,LICENSE-APACHE} "$tree/uv/"
python3 scripts/orca_uv_crate_sources.py "$tree/uv/Cargo.lock" "$tree/uv/crates" "$tree/uv/crate-notice-inventory.json"
curl -fLsS --retry 3 --max-time 300 \
  "https://github.com/astral-sh/uv/releases/download/$uv_version/uv-x86_64-unknown-linux-gnu.tar.gz" -o "$work/uv-binary.tar.gz"
printf '%s  %s\n' "$uv_archive_sha" "$work/uv-binary.tar.gz" | sha256sum --check
tar -xOf "$work/uv-binary.tar.gz" uv-x86_64-unknown-linux-gnu/uv > "$work/uv-binary"
uv_sha=$(sha256sum "$work/uv-binary" | cut -d ' ' -f1)
grep -Fx "$uv_sha  ./resources/tools/uv/uv" "$tree/evidence/runtime-files.sha256"
objcopy --dump-section ".dep-v0=$tree/uv/uv-dep-v0.bin" "$work/uv-binary" "$work/uv-copy"
python3 scripts/orca_uv_auditable_evidence.py "$tree/uv/uv-dep-v0.bin" "$tree/uv/Cargo.lock" \
  "$tree/uv/crate-notice-inventory.json" "$tree/uv/crates" "$uv_version" "$tree/uv/uv-binary-dependency-evidence.json"
cp -r docker/licenses/orca-dependency-notices "$tree/third-party-notices"
# Exact embedded uv 0.13.7 has three additional archive-family crates
# with no licence-named member. The checksum-pinned crate VCS metadata
# identifies the same upstream checkout for all three.
codec_rev=147d8d21524d5610e9488c93a7eac4a1cca7f3ab
for notice in LICENSE-MIT LICENSE-APACHE; do
  curl -fLsS --retry 3 --max-time 120 \
    "https://raw.githubusercontent.com/astral-sh/astral-codec/$codec_rev/$notice" \
    -o "$tree/third-party-notices/uv-astral-codec-0.0.15-$notice"
done
python3 - "$tree/third-party-notices/manifest.json" "$codec_rev" <<'MANIFEST'
import json
import sys
from pathlib import Path

manifest = Path(sys.argv[1])
revision = sys.argv[2]
data = json.loads(manifest.read_text())
crates = [
    {"name": name, "version": "0.0.15", "sha256": sha, "vcs": revision}
    for name, sha in (
        ("archive-trait", "999bf88cc483664cab77700ca2fdfb0415a73412abe284ef5bc2319d00938e00"),
        ("tar-codec", "b9dad615e50d181afea4bafea23dacb8e33ed52dde06503813570634b932d467"),
        ("tar-framing", "563e8181b47c9cdcce569eae3ad431eec71543d6269dd60c7bd2350f70bcd233"),
    )
]
for filename, sha, blob in (
    ("LICENSE-MIT", "860e3d7a86b84e6a7012c7a635fc64df475cebc6cce34dfeb73a5982ec58176c", "014835144877ea9c926d027ece3e1a26290cf481"),
    ("LICENSE-APACHE", "c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4", "261eeb9e9f8b2b4b0d119366dda99c6fd7d35c64"),
):
    data["uv"].append({
        "file": "uv-astral-codec-0.0.15-" + filename,
        "sha256": sha,
        "git_blob": blob,
        "evidence": "verified-upstream-file",
        "source_url": f"https://github.com/astral-sh/astral-codec/blob/{revision}/{filename}",
        "crates": crates,
    })
manifest.write_text(json.dumps(data, indent=2) + "\n")
MANIFEST
python3 scripts/check_orca_dependency_notices.py --bundle "$tree/third-party-notices" \
  --uv-evidence "$tree/uv/uv-binary-dependency-evidence.json" --crates "$tree/uv/crates"
# Preserve package files, original notice texts and evidence, not runtime binaries.
cp "$tree/evidence/"{supplement-identity.txt,candidate-identity.json,ubuntu-runtime.tsv,static-source.txt} supplement-evidence/
cp "$tree/uv/uv-binary-dependency-evidence.json" supplement-evidence/
cp -r "$tree/ubuntu/notices" supplement-evidence/ubuntu-notices
(
  cd "$tree"
  find . -type f ! -name SHA256SUMS -print0 | LC_ALL=C sort -z | xargs -0 sha256sum > SHA256SUMS
  sha256sum --quiet --check SHA256SUMS
)
asset=orca-2.5.4-mv1-source-supplement.tar.gz
tar --sort=name --owner=0 --group=0 --numeric-owner --mtime='UTC 2026-12-15' -C "$tree" -cf - . | gzip -n > "supplement-output/$asset"
test "$(stat -c %s "supplement-output/$asset")" -lt 2147483648
(cd supplement-output && sha256sum "$asset" > SHA256SUMS)
cat supplement-output/SHA256SUMS | tee -a "${GITHUB_STEP_SUMMARY:-/dev/null}"
