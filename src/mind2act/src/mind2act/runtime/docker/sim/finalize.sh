#!/usr/bin/env bash
# agent 停了之后，Harbor 在仿真容器里执行它：让 server 收尾，等结果写完，再让 verifier 能读 /runs。
#
#   finalize.sh
#
# 退出码：0 这一局有结果；1 没有结果（server 已经没了，或者等满 300 秒）。
# 默认路径就是容器里的；测试用 M2A_RUNS、M2A_LOG_DIR、M2A_FINALIZE_POLL_S 指到别处。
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
