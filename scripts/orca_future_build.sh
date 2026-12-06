#!/usr/bin/env bash
set -euo pipefail
release="$1"
version="${release%-mv*}"
root="$PWD"
review="$root/review"
evidence="$review/build"
python3 scripts/orca_future_release.py prepare "$release" upstream "$review"
cp .github/workflows/orca-future-build.yml "$evidence/build-workflow.yml"
cp scripts/orca_future_release.py "$evidence/release-tool.py"
cp scripts/orca_future_build.sh "$evidence/build-script.sh"
cp scripts/build_orca_253_reference_fixture.py "$evidence/candidate-fixtures.py"
cp scripts/probe_orca_253_candidate.py "$evidence/candidate-probe.py"
cp scripts/build_slicer_multimodel_fixture.py "$evidence/fixture-models.py"
cp scripts/orca_future_probe.py "$evidence/probe-wrapper.py"
cp slicer_worker/Dockerfile.bundle "$evidence/Dockerfile.bundle"
git archive HEAD scripts slicer_worker docker/licenses LICENSE THIRD_PARTY_NOTICES.md docs/development/orca-corresponding-source.md | gzip > "$evidence/notices.tar.gz"
(
 cd upstream
 ./build_linux.sh -g -r -j 2 -d
 ./build_linux.sh -g -r -j 2 -si
) 2>&1 | tee "$evidence/build.log"
mapfile -t assets < <(find upstream/build -maxdepth 1 -type f -name 'OrcaSlicer_Linux_V*.AppImage' -size +100M)
test "${#assets[@]}" -eq 1
mkdir output
binary="OrcaSlicer_Linux_V${version}_MakerVault.AppImage"
cp "${assets[0]}" "output/$binary"
sha=$(sha256sum "output/$binary" | cut -d ' ' -f1)
{
 uname -a
 docker images --no-trunc
 docker image ls -q | sort -u | xargs -r docker image inspect
 git -C upstream rev-parse HEAD
} > "$evidence/environment.txt"
find upstream/deps/build upstream/build -type f \( -name CMakeCache.txt -o -name link.txt -o -name '*.ninja' \) -print0 |
  sort -z | xargs -0 -r sha256sum > "$evidence/link-inputs.txt"
test -s "$evidence/link-inputs.txt"
find upstream/deps/build upstream/build -type f \( -name CMakeCache.txt -o -name link.txt -o -name '*.ninja' \) -print0 |
  tar --null -T - -czf "$evidence/link-configuration.tar.gz"
find upstream/deps/build -type f -name '*.a' -print0 | sort -z |
  xargs -0 -r sha256sum > "$evidence/dependency-inventory.txt"
test -s "$evidence/dependency-inventory.txt"
find upstream/deps/build -type d -name '*-prefix' -prune -print0 |
  while IFS= read -r -d '' prefix; do
    find "$prefix/src" -mindepth 1 -maxdepth 1 ! -name '*-build' ! -name '*-stamp' ! -name '*-tmp' -print0
  done > "$evidence/dependency-source-paths.nul"
test -s "$evidence/dependency-source-paths.nul"
tr '\0' '\n' < "$evidence/dependency-source-paths.nul" > "$evidence/dependency-source-paths.txt"
tar --exclude-vcs --null -T "$evidence/dependency-source-paths.nul" -czf "$evidence/captured-dependency-sources.tar.gz"
rm "$evidence/dependency-source-paths.nul"
chmod +x "output/$binary"
mkdir runtime
(cd runtime && "../output/$binary" --appimage-extract >/dev/null)
(cd runtime/squashfs-root && find . -type f -print0 | sort -z | xargs -0 -r sha256sum) > "$evidence/runtime-files.sha256"
(cd runtime/squashfs-root && find . -type f -exec file {} + | grep ELF) > "$evidence/runtime-elf.txt"
test -s "$evidence/runtime-elf.txt"
python3 -m slicer_worker.stage_engines --engine orcaslicer "$version" "output/$binary" "$sha" --destination slicer-engine-assets
docker build -f slicer_worker/Dockerfile.bundle -t makervault-orca-future:ci .
image=$(docker image inspect --format '{{.Id}}' makervault-orca-future:ci)
python3 scripts/orca_future_probe.py config "$version" "$sha" "$image"
python3 -m venv /tmp/orca-fixtures
/tmp/orca-fixtures/bin/pip install --disable-pip-version-check 'defusedxml==0.7.1'
(
 /tmp/orca-fixtures/bin/python scripts/orca_future_probe.py fixtures upstream
 /tmp/orca-fixtures/bin/python scripts/build_slicer_multimodel_fixture.py --output /tmp/orca-plate.3mf --material-output /tmp/orca-two-tool.3mf
 python3 scripts/orca_future_probe.py test "$version"
) 2>&1 | tee "$evidence/acceptance.log"
python3 - "$release" "$sha" <<'PY'
import json, subprocess, sys
from pathlib import Path
p = Path("review/build")
config = json.loads((p / "manifest.json").read_text())
(p / "identity.json").write_text(json.dumps(dict(release=sys.argv[1], upstream=config["upstream"], tooling=subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip(), binary_sha256=sys.argv[2])) + "\n")
PY
printf '%s\n' 'Candidate only. Review actual static and runtime dependencies, applicable source and notices, build/install scripts, relinking obligations and acceptance evidence before approving publication. Captured build trees alone do not establish completeness.' > "$evidence/REVIEW_REQUIRED.txt"
archive="orca-${release}-source.tar.gz"
tar -czf "output/$archive" -C review .
(cd output && sha256sum "$binary" "$archive" > SHA256SUMS)
python3 scripts/orca_future_release.py verify "$release" "$(git rev-parse HEAD)" output
cat output/SHA256SUMS >> "$GITHUB_STEP_SUMMARY"
