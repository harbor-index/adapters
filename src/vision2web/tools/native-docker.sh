#!/bin/sh
# The Docker CLI releases a stopped --rm container name asynchronously on some hosts.
# Pass the original command through and never stop or remove a conflicting container.
set -eu
real=${V2W_DOCKER_CLI:?Set V2W_DOCKER_CLI to the absolute Docker CLI path}
case "$real" in /*) ;; *) echo 'Expected an absolute Docker CLI path' >&2; exit 2 ;; esac
if [ "${1:-}" = create ] && [ "${2:-}" = --name ] && [ "${3:-}" = "${V2W_EXPECTED_NAME:?Missing target name}" ]; then
    n=0
    while "$real" container inspect --format '{{.Id}}' "$3" >/dev/null 2>&1; do
        if [ "$n" -ge 80 ]; then echo 'Native Docker name remains in use' >&2; exit 75; fi
        sleep 0.05
        n=$((n+1))
    done
    printf 'Native create waited for %s busy name checks\n' "$n" >&2
fi
exec "$real" "$@"
