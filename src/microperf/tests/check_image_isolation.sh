#!/usr/bin/env bash
# Exercise the real Hotel build, startup and teardown on a disposable Docker daemon.
set -eu
TESTS="$(cd "$(dirname "$0")/../src/microperf/task-template/tests" && pwd)"
source "$TESTS/runners.sh"
SYSTEM=hotel
STARTUP_WAIT=0
tmp=$(mktemp -d)
export probe="microperf-probe-$$-$RANDOM"
cleanup() {
  docker rm -f "$probe" >/dev/null 2>&1 || true
  docker image rm "$probe:latest" >/dev/null 2>&1 || true
  rm -rf "$tmp"
}
trap cleanup EXIT

# Probe the live service at the point where the load generator would run.
mkdir -p "$tmp/degraded/wrk2"
cat > "$tmp/degraded/wrk2/wrk" <<'PROBE'
#!/bin/sh
set -eu
docker exec "$probe" cat /version > marker
docker inspect -f '{{.Config.Image}} {{.Image}} {{index .Config.Labels "com.docker.compose.project"}}' "$probe" >> images
printf '#[Mean = 1.0, StdDeviation = 0.0]\nRequests/sec: 1\n  1 requests in 1s\n'
PROBE
chmod +x "$tmp/degraded/wrk2/wrk"

for version in degraded reference agent; do
  dir="$tmp/$version/hotelReservation"
  mkdir -p "$dir"
  echo "$version" > "$dir/version"
  printf 'FROM alpine\nCOPY version /version\nCMD ["sleep", "120"]\n' > "$dir/Dockerfile"
  cat > "$dir/docker-compose.yml" <<YAML
name: $probe
services:
  api:
    build: .
    image: $probe:latest
    container_name: $probe
    pull_policy: never
YAML
  result=$(run_hotel "$tmp/$version" "$tmp/degraded" "$tmp/$version.log")
  if [[ $result != *" OK" ]] || ! cmp "$dir/version" "$tmp/degraded/marker"; then
    cat "$tmp/$version.log" >&2
    exit 1
  fi
  echo "$version $(tail -1 "$tmp/degraded/images")"
done

# The fixture deliberately uses different source bytes for all three versions.
for field in 1 2 3; do
  if [[ $(cut -d' ' -f"$field" "$tmp/degraded/images" | sort -u | wc -l) -ne 3 ]]; then
    echo "Expected distinct image names, image IDs and Compose projects" >&2
    exit 1
  fi
done

# An image-only submission must stop before starting a service or measuring it.
sed -i '/^    build:/d' "$dir/docker-compose.yml"
result=$(run_hotel "$tmp/agent" "$tmp/degraded" "$tmp/rejected.log")
[[ $result == *" COMPOSE_REJECTED" && $(wc -l < "$tmp/degraded/images") -eq 3 ]]
echo "PASS: all live markers matched and the missing build was rejected"
