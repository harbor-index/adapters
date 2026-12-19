#!/usr/bin/env bash
# Harbor runs this after the agent exits. Ask the server to finish and expose
# the collected /runs to the verifier. Exit 0 for a completed episode, 1 if the
# server disappears or the wait expires (300 seconds by default).
# M2A_RUNS, M2A_LOG_DIR and M2A_FINALIZE_POLL_S override container defaults.
set -uo pipefail
runs=${M2A_RUNS:-/runs}
logs=${M2A_LOG_DIR:-/var/log/m2a}
poll_s=${M2A_FINALIZE_POLL_S:-2}
touch "$runs/finalize.request"
server_pid=$(cat "$logs/server.pid" 2>/dev/null || true)
server_gone() {
  [[ -n $server_pid ]] && [[ ! -e /proc/$server_pid || $(awk '{print $3}' "/proc/$server_pid/stat" 2>/dev/null) == Z ]]
}
for _ in $(seq 1 150); do
  [[ -f $runs/finalized ]] && break
  if server_gone; then
    echo "m2a: the server process is gone and left no result" >&2
    break
  fi
  sleep "$poll_s"
done
cp "$logs/server.log" "$runs/server-stdout.log" 2>/dev/null || true
chmod -R u+rwX,go+rX "$runs" 2>/dev/null || true
[[ -f $runs/finalized ]] || { echo "m2a: no result for this episode" >&2; exit 1; }
