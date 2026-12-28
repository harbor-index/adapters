#!/bin/sh
set -eu

ready=/tmp/harbor-docker-egress-control-sidecar.ready
network-policy init
umask 077
python /opt/egress-sidecar/configure-gost.py > /run/physci-gost.json
umask 022
gost -C /run/physci-gost.json &
gost_pid=$!
trap 'rm -f "$ready"; kill "$gost_pid" 2>/dev/null || true' EXIT
trap 'exit 143' TERM
trap 'exit 130' INT

case "${EGRESS_CONTROL_INITIAL_NETWORK_MODE:-public}" in
    public) network-policy allow-all ;;
    no-network) network-policy deny-all ;;
    allowlist)
        set -f
        network-policy allow ${EGRESS_CONTROL_INITIAL_ALLOWED_HOSTS:-}
        ;;
    *) exit 2 ;;
esac

kill -0 "$gost_pid"
touch "$ready"
wait "$gost_pid"
