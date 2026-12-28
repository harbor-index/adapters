#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
probe_url=${1:-}

kernel=$(docker info --format '{{.KernelVersion}}')
if [[ -z $kernel ]]; then
    printf 'Unable to read the Docker daemon kernel.\n' >&2
    exit 1
fi
printf 'Docker daemon kernel: %s\n' "$kernel"
image=$(.venv/bin/python - <<'PY'
import asyncio

from harbor.environments.docker.utils import default_docker_platform, ensure_docker_image_built
from physcibench.harbor_legacy_egress import LegacyDockerEnvironment


async def main():
    environment = LegacyDockerEnvironment
    image = await ensure_docker_image_built(
        docker_name=environment._EGRESS_CONTROL_SIDECAR_DOCKER_NAME,
        docker_build_context=environment._EGRESS_CONTROL_SIDECAR_CONTEXT_PATH,
        dockerfile_path=environment._egress_control_sidecar_dockerfile_path(),
        build_args={},
        platform=await default_docker_platform(),
    )
    print(image)


asyncio.run(main())
PY
)

token=$(.venv/bin/python -c 'import secrets; print(secrets.token_hex(6))')
network="physci-egress-$token"
origin="$network-origin"
sidecar="$network-sidecar"
cleanup() {
    docker rm -f "$sidecar" "$origin" >/dev/null 2>&1 || true
    docker network rm "$network" >/dev/null 2>&1 || true
}
trap cleanup EXIT

network_options=(--internal)
if [[ -n "$probe_url" ]]; then
    network_options=()
fi
docker network create "${network_options[@]}" "$network" >/dev/null
docker run --detach --pull=never --name "$origin" --network "$network" \
    --network-alias allowed.test --network-alias blocked.test \
    --user 65534:65534 --cap-drop ALL --security-opt no-new-privileges \
    "$image" python -m http.server 8080 --directory /tmp >/dev/null
trap 'docker logs "$sidecar" >&2 || true' ERR

start_sidecar() {
    docker run --detach --pull=never --name "$sidecar" --network "$network" \
        --env PHYSCI_HARBOR_UPSTREAM_PROXY \
        --cap-add NET_ADMIN --sysctl net.ipv6.conf.all.disable_ipv6=1 \
        --sysctl net.ipv6.conf.default.disable_ipv6=1 --entrypoint /opt/egress-sidecar/entrypoint.sh \
        "$image" >/dev/null

    local attempt
    for ((attempt = 0; attempt < 20; attempt++)); do
        if docker exec "$sidecar" test -f /tmp/harbor-docker-egress-control-sidecar.ready; then
            return
        fi
        sleep 1
    done
    docker logs "$sidecar" >&2
    return 1
}

PHYSCI_HARBOR_UPSTREAM_PROXY= start_sidecar

check_requests() {
    docker run --rm --interactive --pull=never --network "container:$sidecar" \
        --user 65534:65534 --cap-drop ALL --security-opt no-new-privileges \
        "$image" python - "$@" <<'PY'
from http.client import HTTPConnection, HTTPException
from pathlib import Path
import socket
import sys
import time

interfaces = Path("/proc/sys/net/ipv6/conf").glob("*/disable_ipv6")
if any(path.read_text().strip() != "1" for path in interfaces):
    raise SystemExit("IPv6 is enabled in the client namespace.")

for host, expected in zip(sys.argv[1::2], sys.argv[2::2], strict=True):
    target = socket.gethostbyname("allowed.test") if host == "direct-ip" else host
    for attempt in range(5 if expected == "allow" else 1):
        conn = HTTPConnection(target, 8080, timeout=5)
        try:
            conn.request("GET", "/")
            allowed = conn.getresponse().status == 200
        except (OSError, HTTPException):
            allowed = False
        finally:
            conn.close()
        if allowed or expected == "deny":
            break
        time.sleep(1)
    if allowed != (expected == "allow"):
        raise SystemExit(f"{host}: expected {expected}, received {'allow' if allowed else 'deny'}.")
    print(f"{host}: {expected}")
PY
}

echo 'Public mode baseline'
check_requests allowed.test allow blocked.test allow direct-ip allow
echo 'Allowlist mode'
docker exec "$sidecar" network-policy allow allowed.test
check_requests allowed.test allow blocked.test deny direct-ip deny
echo 'Deny-all mode'
docker exec "$sidecar" network-policy deny-all
check_requests allowed.test deny blocked.test deny direct-ip deny
echo 'Restored public mode'
docker exec "$sidecar" network-policy allow-all
check_requests allowed.test allow blocked.test allow direct-ip allow

if [[ -n "$probe_url" ]]; then
    probe_host=$(.venv/bin/python -c '
import sys
from urllib.parse import urlsplit
url = urlsplit(sys.argv[1])
if url.scheme != "https" or not url.hostname or url.username or url.password:
    raise SystemExit("Expected an HTTPS Predictor URL without credentials.")
print(url.hostname)
' "$probe_url")
    if [[ -n "${PHYSCI_HARBOR_UPSTREAM_PROXY:-}" ]]; then
        docker rm -f "$sidecar" >/dev/null
        start_sidecar
    fi
    docker exec "$sidecar" network-policy allow "$probe_host"
    docker run --rm --interactive --pull=never --network "container:$sidecar" \
        --user 65534:65534 --cap-drop ALL --security-opt no-new-privileges \
        "$image" python - "$probe_url" "$probe_host" <<'PY'
import socket
import sys
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, build_opener

url, host = sys.argv[1:]
socket.getaddrinfo(host, 443, socket.AF_INET, socket.SOCK_STREAM)
print(f"Predictor DNS: {host} resolved", flush=True)
try:
    with build_opener(ProxyHandler({})).open(url, timeout=20) as response:
        status = response.status
except HTTPError as error:
    status = error.code
if status not in (200, 401):
    raise SystemExit(f"Unexpected Predictor HTTP {status}")
print(f"Predictor HTTPS: HTTP {status} (no API key sent)")

blocked_url = "https://api.crossref.org/works?rows=0" if host != "api.crossref.org" else "https://huggingface.co/"
try:
    build_opener(ProxyHandler({})).open(blocked_url, timeout=8).close()
except HTTPError as error:
    raise SystemExit(f"Unlisted HTTPS host received HTTP {error.code}.") from None
except URLError:
    print("Unlisted HTTPS host: denied")
else:
    raise SystemExit("Unlisted HTTPS host was reachable.")
PY
fi
