#!/usr/bin/env bash
# Run only on a disposable Docker runner. No host ports or production mounts.
set -euo pipefail
# Django runs the explicit methods in order. Use the same schedule to consume
# handoffs and to verify result markers, so the browser cannot wait on a
# later test while Django is waiting on the current test.
browser_cases=(
  desktop:test_desktop
  mobile:test_mobile
  desktop-nozzle:test_desktop_signed_nozzle
  desktop-nozzle-seam-adhesion:test_desktop_signed_nozzle_seam_adhesion
  desktop-artillery-nozzle:test_desktop_artillery_signed_nozzle
  mobile-nozzle:test_mobile_signed_nozzle
  mobile-nozzle-combined:test_mobile_signed_nozzle_combined
  mobile-nozzle-support:test_mobile_signed_nozzle_support
  mobile-nozzle-seam-auto-support:test_mobile_signed_nozzle_seam_auto_support
  mobile-nozzle-controls:test_mobile_signed_nozzle_plate_controls
  mobile-nozzle-pair-controls:test_mobile_signed_nozzle_pair_controls
  mobile-object-walls:test_mobile_signed_object_walls
  mobile-adaptive-layers:test_mobile_signed_adaptive_layers
  mobile-tree-support:test_mobile_signed_tree_support
  mobile-plate-support-adhesion:test_mobile_signed_plate_support_adhesion
  mobile-plate-quality-speed:test_mobile_signed_plate_quality_speed
  mobile-plate-process:test_mobile_signed_plate_process
  mobile-exterior-surfaces:test_mobile_signed_exterior_surfaces
  mobile-infill-pattern:test_mobile_signed_infill_pattern
  mobile-seam-position:test_mobile_signed_seam_position
  mobile-ironing:test_mobile_signed_ironing
  mobile-support-placement:test_mobile_signed_support_placement
  mobile-raft:test_mobile_signed_raft
  desktop-solid-edits:test_desktop_signed_solid_edits
  desktop-archive:test_desktop_project_archive
  mobile-mixed-seam:test_mobile_mixed_painted_and_plain_plate
)
if (( $# < 1 || $# > 2 )); then
  echo "Usage: $0 {qualified-cura-versions-directory|--list-browser-scenarios} [all|1|2]" >&2
  exit 2
fi
shard=${2-all}
mid=$(( (${#browser_cases[@]} + 1) / 2 ))
queue_tests=(core.tests.test_cura_container_staging)
case "$shard" in
  all) ;;
  1) browser_cases=("${browser_cases[@]:0:mid}") ;;
  2) browser_cases=("${browser_cases[@]:mid}"); queue_tests=() ;;
  *) echo "Unknown Cura browser shard: $shard" >&2; exit 2 ;;
esac
test "${#browser_cases[@]}" -gt 0
if [[ $1 == --list-browser-scenarios ]]; then
  printf '%s\n' "${browser_cases[@]%%:*}"
  exit 0
fi
printf 'Cura browser shard: %s (%d scenarios, %d dedicated queue suites)\n' \
  "$shard" "${#browser_cases[@]}" "${#queue_tests[@]}"
browser_tests=()
for case_spec in "${browser_cases[@]}"; do
  browser_tests+=("core.tests.test_slicer_cura_browser.CuraLiveBrowserTests.${case_spec#*:}")
done
runtime=$(realpath "${1:?supply the qualified Cura 5.14.0 store (cura-versions)}")
[[ -d $runtime/5.14.0/5.14.0 && -s $runtime/5.14.0/qualification.json ]]
receipt=$(sha256sum "$runtime/5.14.0/5.14.0/source-receipt.json" | cut -d ' ' -f 1)
prefix="mv-cura-$(python3 -c 'import secrets; print(secrets.token_hex(6))')"
network="$prefix-net"
store="$prefix-store"
slicer="$prefix-slicer"
pg="$prefix-postgres"
redis="$prefix-redis"
app="$prefix-app"
browser="$prefix-browser"
exchange=$(mktemp -d)
# The parent directory stays host-private. Only the inner fixture directory
# is mounted, and the app's unprivileged UID can publish its ephemeral input.
mkdir -m 0777 "$exchange/requests"

cleanup() {
  for name in "$browser" "$app" "$slicer" "$pg" "$redis"; do
    if docker container inspect "$name" >/dev/null 2>&1; then
      printf '\n--- %s ---\n' "$name" >&2
      docker logs --tail 100 "$name" >&2 || true
    fi
    docker rm -f -v "$name" >/dev/null 2>&1 || true
  done
  docker volume rm "$store" >/dev/null 2>&1 || true
  docker network rm "$network" >/dev/null 2>&1 || true
  docker image rm "$prefix-app:ci" "$prefix-slicer:ci" "$prefix-browser:ci" >/dev/null 2>&1 || true
  rm -rf -- "$exchange"
}
trap cleanup EXIT
secret() { python3 -c 'import secrets; print(secrets.token_hex(32))'; }
export SLICER_WORKER_TOKEN=$(secret) SLICER_INSTALLER_TOKEN=$(secret)
export POSTGRES_PASSWORD=$(secret) MAKERVAULT_STORAGE_KEY=$(secret)
export MAKERVAULT_SLICER_WORKER_TOKEN=$SLICER_WORKER_TOKEN
export MAKERVAULT_SLICER_INSTALLER_TOKEN=$SLICER_INSTALLER_TOKEN

docker build -f slicer_worker/Dockerfile.generic -t "$prefix-slicer:ci" .
image=$(docker image inspect --format '{{.Id}}' "$prefix-slicer:ci")
docker build -t "$prefix-app:ci" \
  --build-arg MAKERVAULT_SLICER_WORKER_IMAGE="$image" \
  --build-arg MAKERVAULT_SLICER_ENGINE_IMAGE_DIGEST="$image" .
printf 'Staging images: app %s, slicer %s\n' "$(docker image inspect --format '{{.Id}}' "$prefix-app:ci")" "$image"

docker build -f frontend/tests/browser/Dockerfile.cura-staging -t "$prefix-browser:ci" .

docker network create --internal "$network" >/dev/null
docker volume create "$store" >/dev/null
# The offline mirror is the already signature-verified CI candidate. Transfer
# it into a fresh store, then let the real installer UID apply its publication
# checks and read-only sharing rules. The app never mounts this store.
docker run --rm --network none --user 0 --entrypoint /bin/sh \
  -v "$runtime:/fixture:ro" -v "$store:/opt/engine-store:rw" "$image" -ec \
  'mkdir -m 0700 /opt/engine-store/cura-versions
   cp -a /fixture/5.14.0 /opt/engine-store/cura-versions/
   chown -R 10002:10002 /opt/engine-store
   chmod 0755 /opt/engine-store'
docker run --rm --network none --user 10002:10002 --entrypoint python3 \
  -v "$store:/opt/engine-store:rw" "$image" -c \
  'from pathlib import Path
from slicer_worker.cura_version_store import publish_cura_version, select_cura_preview_version
store = Path("/opt/engine-store/cura-versions")
publish_cura_version(store, "5.14.0", share_with_worker=True)
select_cura_preview_version(store, "5.14.0")'
docker run -d --name "$slicer" --network "$network" --network-alias makervault-slicer \
  --read-only --init --cap-drop ALL --cap-add SETUID --cap-add SETGID --cap-add KILL \
  --security-opt no-new-privileges:true --tmpfs /tmp:rw,nosuid,size=1g,mode=1777 \
  -v "$store:/opt/engine-store:rw" -e SLICER_WORKER_TOKEN -e SLICER_INSTALLER_TOKEN \
  -e MAKERVAULT_CURA_PREVIEW_SLICING=1 -e 'SLICER_ENGINES_JSON={}' "$image" >/dev/null
# Use the same major services as the candidate Compose stack.
docker run -d --name "$pg" --network "$network" --network-alias postgres \
  -e POSTGRES_DB=cura_staging -e POSTGRES_USER=cura_staging -e POSTGRES_PASSWORD postgres:18.6 >/dev/null
docker run -d --name "$redis" --network "$network" --network-alias redis redis:8.10.1-alpine >/dev/null
for attempt in {1..60}; do
  if docker exec "$pg" pg_isready -h 127.0.0.1 -U cura_staging -d cura_staging &&
     docker exec "$redis" redis-cli ping | grep -qx PONG &&
     docker exec "$slicer" python3 -c \
       'import socket; [socket.create_connection(("127.0.0.1", port), 2).close() for port in (8088, 8091)]'; then
    break
  fi
  test "$attempt" -lt 60
  sleep 2
done

docker exec -u 10001:10001 "$slicer" python3 -c \
  'import os; from pathlib import Path; from slicer_worker.cura_version_store import read_worker_cura_version
p = Path("/opt/engine-store"); assert os.geteuid() == 10001 and not os.access(p, os.W_OK)
r, _ = read_worker_cura_version(p / "cura-versions", "5.14.0"); assert not os.access(r, os.W_OK)'
docker exec -u 10002:10002 "$slicer" python3 -c \
  'import os; assert os.geteuid() == 10002 and os.access("/opt/engine-store", os.W_OK)'

# Run the app image under its deployment UID. Mount the shared standalone
# fixture/helper sources, never a signed runtime or app business code.
# The test bypasses the production entrypoint that provisions writable
# backups. Keep its maintenance lock/state inside the disposable container.
docker run -d --name "$app" --network "$network" --user 911:911 --entrypoint python \
  -v "$PWD/scripts:/app/scripts:ro" -v "$PWD/slicer_worker:/app/slicer_worker:ro" \
  -v "$exchange/requests:/browser-handoff:rw" -e MAKERVAULT_CURA_BROWSER_HANDOFF=/browser-handoff \
  -e MAKERVAULT_CURA_TEST_BROWSER=1 -e PYTHONPATH=/app:/app/backend \
  -e DJANGO_DEBUG=1 -e DATABASE_HOST=postgres -e DATABASE_PORT=5432 \
  -e POSTGRES_DB=cura_staging -e POSTGRES_USER=cura_staging -e POSTGRES_PASSWORD \
  -e REDIS_URL=redis://redis:6379/14 -e MAKERVAULT_STORAGE_KEY \
  -e MAKERVAULT_BACKUP_ROOT=/tmp/mv-cura-backups \
  -e MAKERVAULT_SLICER_WORKER_URL=http://makervault-slicer:8088 -e MAKERVAULT_SLICER_WORKER_TOKEN \
  -e MAKERVAULT_SLICER_INSTALLER_URL=http://makervault-slicer:8091 -e MAKERVAULT_SLICER_INSTALLER_TOKEN \
  -e MAKERVAULT_CURA_PREVIEW_SLICING=1 -e MAKERVAULT_CURA_OFFLINE_JOBS=1 \
  -e MAKERVAULT_CURA_CONTAINER_ACCEPTANCE=1 -e MAKERVAULT_CURA_CONTAINER_RECEIPT="$receipt" \
  "$prefix-app:ci" /app/backend/manage.py test "${queue_tests[@]}" \
    "${browser_tests[@]}" --noinput -v 2 >/dev/null

# Browser joins only the app's network namespace, so Vite and the Django
# test server use their normal loopback-only setup. The runner passes exactly
# the known test payloads over stdin; there are no public listeners,
# Docker sockets mounted into test containers, or production credentials.
for case_spec in "${browser_cases[@]}"; do
  viewport=${case_spec%%:*}
  request="$exchange/requests/$viewport.json"
  deadline=$((SECONDS + 480))
  while [[ ! -f $request ]]; do
    if [[ $(docker inspect --format '{{.State.Running}}' "$app") != true ]]; then
      status=$(docker wait "$app")
      echo "The application exited with code $status before requesting the $viewport Chromium test." >&2
      exit 1
    fi
    if (( SECONDS >= deadline )); then
      echo "Timed out waiting for the application to request the $viewport Chromium test." >&2
      exit 1
    fi
    sleep 1
  done
  status=0
  timeout --kill-after=10s 180s docker run --rm -i --name "$browser" --init \
    --network "container:$app" --shm-size 256m --cap-drop ALL --security-opt no-new-privileges:true \
    "$prefix-browser:ci" < "$request" || status=$?
  rm -f -- "$request"
  printf '%d\n' "$status" > "$exchange/requests/$viewport.pending-result"
  mv -- "$exchange/requests/$viewport.pending-result" "$exchange/requests/$viewport.done"
  if (( status != 0 )); then
    docker rm -f "$browser" >/dev/null 2>&1 || true
    # Let Django report the failing assertion and clean up its test database.
    # Continue only if it asks for the next explicit viewport.
  fi
done
status=$(docker wait "$app")
docker logs "$app"
test "$status" -eq 0
