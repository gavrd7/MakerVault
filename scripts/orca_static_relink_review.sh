#!/usr/bin/env bash
# Disposable evidence build only: never use the modified executable for distribution.
set -euo pipefail
: "${ORCA_DOCKER_IMAGE:?Set the isolated upstream builder image tag}"
root=$(realpath "$1")
evidence=$(realpath -m "$2")
mkdir -p "$evidence"
cd "$root"
test ! -e deps/build
test ! -e build
workspace=/__w/OrcaSlicer/OrcaSlicer
marker=MAKERVAULT_LIBNOISE_RELINK_EVIDENCE_2026

# Capture a per-target map, not a global linker flag that another target could overwrite.
cat >> src/CMakeLists.txt <<'EOF'

# Disposable MakerVault relink audit instrumentation (not part of distributed source).
target_link_options(OrcaSlicer PRIVATE "-Wl,-Map=${CMAKE_BINARY_DIR}/orca-relink.map")
EOF
git diff -- src/CMakeLists.txt > "$evidence/link-map-instrumentation.patch"
git rev-parse HEAD > "$evidence/upstream-commit.txt"

# Use the same upstream Ubuntu builder and release settings as the original workflows.
# No dependency prefix or application binary cache is restored.
./build_linux.sh -g -r -j 2 -d
docker image inspect "$ORCA_DOCKER_IMAGE" --format '{{.Id}}' > "$evidence/builder-image-id.txt"
docker run --rm "$ORCA_DOCKER_IMAGE" bash -c \
    'cmake --version; gcc --version; ld --version; dpkg-query -W' > "$evidence/build-environment.txt"

# Build the main target directly inside the same runner container. This uses
# the upstream release configure settings without packaging an AppImage.
in_builder() {
    docker run --rm --user "$(id -u):$(id -g)" \
        -e HOME=/tmp -e CMAKE_BUILD_PARALLEL_LEVEL=2 \
        -e CI=true -e GITHUB_ACTIONS=true -e "GITHUB_WORKSPACE=$workspace" \
        -e RUNNER_OS=Linux -e RUNNER_TEMP=/tmp \
        -e CMAKE_POLICY_VERSION_MINIMUM=3.5 \
        -v "$root:$workspace" -w "$workspace" "$ORCA_DOCKER_IMAGE" "$@"
}
in_builder cmake -S . -B build -G 'Ninja Multi-Config' -DSLIC3R_PCH=ON -DORCA_TOOLS=ON
in_builder cmake --build build --config Release --target OrcaSlicer
binary=build/src/Release/orca-slicer
map=build/orca-relink.map
test -s "$binary"
test -s "$map"
# The archive member must actually be present in the map, not just named in
# the configuration. Keep the full map for the other static dependencies.
grep -E 'liblibnoise_static[.]a\([^)]*noisegen[^)]*\)' "$map" > "$evidence/baseline-libnoise-map.txt"
if grep -aqF "$marker" "$binary"; then
    echo 'Unexpected audit marker in unmodified executable' >&2
    exit 1
fi
sha256sum "$binary" > "$evidence/baseline-executable.sha256"
gzip -c "$map" > "$evidence/baseline-link.map.gz"
cp build/CMakeCache.txt "$evidence/application-CMakeCache.txt"
cp deps/build/CMakeCache.txt "$evidence/dependency-CMakeCache.txt"
find deps/build/OrcaSlicer_dep/usr/local/lib -type f -name '*.a' -print0 | sort -z | xargs -0 -r sha256sum > "$evidence/baseline-static-archives.sha256"

# Confirm that the actual dependency compilation source is the original pinned
# archive member before making the disposable modified-library test.
noise_src=deps/build/dep_libnoise-prefix/src/dep_libnoise/src/noisegen.cpp
noise_build=deps/build/dep_libnoise-prefix/src/dep_libnoise-build
test -f "$noise_src"
test -f "$noise_build/CMakeCache.txt"
mapfile -t archives < <(find deps/build/OrcaSlicer_dep/usr/local/lib -type f -name liblibnoise_static.a)
test "${#archives[@]}" -eq 1
archive="${archives[0]}"
sha256sum "$archive" > "$evidence/baseline-libnoise.sha256"
curl -fLsS --retry 3 --retry-all-errors --connect-timeout 30 --max-time 240 \
    'https://github.com/SoftFever/Orca-deps-libnoise/archive/refs/tags/1.0.zip' \
    -o "$evidence/libnoise-1.0.zip"
printf '%s  %s\n' 96ffd6cc47898dd8147aab53d7d1b1911b507d9dbaecd5613ca2649468afd8b6 \
    "$evidence/libnoise-1.0.zip" | sha256sum -c -
python3 - "$noise_src" "$evidence/libnoise-1.0.zip" "$marker" <<'PY'
import pathlib
import sys
import zipfile

source = pathlib.Path(sys.argv[1])
original = source.read_bytes()
with zipfile.ZipFile(sys.argv[2]) as z:
    matches = [n for n in z.namelist() if n.endswith("/src/noisegen.cpp")]
    if len(matches) != 1 or z.read(matches[0]) != original:
        raise SystemExit("Actual libnoise source does not match the pinned archive")
needle = b"NoiseQuality noiseQuality)\n{\n  // Create a unit-length cube"
# Insert in both coherent-noise functions: volatile read keeps the marker in
# the linked object without changing calculated noise values.
if original.count(needle) != 2:
    raise SystemExit("Unexpected pinned libnoise source layout")
replacement = (b"NoiseQuality noiseQuality)\n{\n"
               b'  static volatile const char mv_relink_marker[] = "' +
               sys.argv[3].encode("ascii") + b'";\n'
               b"  (void)mv_relink_marker[0];\n  // Create a unit-length cube")
source.with_suffix(".cpp.original").write_bytes(original)
source.write_bytes(original.replace(needle, replacement))
PY
diff -u --label a/src/noisegen.cpp --label b/src/noisegen.cpp \
    "$noise_src.original" "$noise_src" > "$evidence/libnoise-test-modification.patch" || test "$?" -eq 1
test -s "$evidence/libnoise-test-modification.patch"
rm "$noise_src.original"
cp "$noise_build/CMakeCache.txt" "$evidence/libnoise-CMakeCache.txt"

# Rebuild only libnoise and install it into the same dependency prefix; then
# incrementally relink the existing Orca application. A changed archive alone
# is not enough: the actual final binary must carry the new marker.
in_builder cmake --build "$noise_build" --config Release --target install
grep -aqF "$marker" "$archive"
sha256sum "$archive" > "$evidence/modified-libnoise.sha256"
if cmp -s "$evidence/baseline-libnoise.sha256" "$evidence/modified-libnoise.sha256"; then
    echo 'Libnoise archive did not change' >&2
    exit 1
fi
# Remove only the disposable executable to force a final link, even if an
# imported archive does not appear in Ninja's incremental dependency graph.
rm "$binary" "$map"
in_builder cmake --build build --config Release --target OrcaSlicer
test -s "$binary"
grep -aqF "$marker" "$binary"
grep -E 'liblibnoise_static[.]a\([^)]*noisegen[^)]*\)' "$map" > "$evidence/relinked-libnoise-map.txt"
sha256sum "$binary" > "$evidence/relinked-executable.sha256"
if cmp -s "$evidence/baseline-executable.sha256" "$evidence/relinked-executable.sha256"; then
    echo 'Final executable did not change' >&2
    exit 1
fi
gzip -c "$map" > "$evidence/relinked-link.map.gz"
printf '%s\n' \
    'Fresh release build and modified-libnoise application relink passed.' \
    'Other dependencies were built with the upstream recipes; no claim of historical byte identity or legal clearance.' \
    'No executable is uploaded or published.' > "$evidence/result.txt"
cat "$evidence/result.txt"
