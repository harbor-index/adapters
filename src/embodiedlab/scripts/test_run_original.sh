#!/bin/bash
# Check the original-side runner without Docker, the simulator or a model endpoint.
set -euo pipefail
runner=$(cd "$(dirname "$0")/../parity" && pwd)/run_original.sh
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
export EMBODIEDLAB_DIR="$tmp" EMBODIEDLAB_DATA="$tmp/data" PARITY_OUT="$tmp/out" PATH="$tmp:$PATH"

cat > "$tmp/embodiedlab" <<'SH'
#!/bin/bash
set -eu
case "$2" in
  start)
    trial="$EMBODIEDLAB_DATA/trials/${!#}"
    mkdir -p "$trial/workspace"
    echo '{"wall_s":60}' > "$trial/trial.json" ;;
  prompt)
    case "${PROMPT_CASE:-ok}" in
      failed) exit 9 ;;
      partial) echo partial; exit 9 ;;
      empty) exit 0 ;;
      blank) printf ' \t\n' ;;
      ok) echo prompt ;;
    esac ;;
  finish)
    echo "$*" >> finish.log
    echo '{"status":"not_submitted"}' > "$EMBODIEDLAB_DATA/trials/$3/result.json" ;;
  *) exit 1 ;;
esac
SH
cat > "$tmp/docker" <<'SH'
#!/bin/bash
echo "$1" >> docker.log
case "$1" in
  run) exit "$RUN_EXIT" ;;
  inspect) echo false ;;
esac
SH
printf '#!/bin/bash\nexit 0\n' > "$tmp/sleep"
chmod +x "$tmp/embodiedlab" "$tmp/docker" "$tmp/sleep"

check_startup_error() {
  local name=parity-pendulum_g-s2-r$1 rc=0
  local record="$EMBODIEDLAB_DATA/trials/$name/agent_end.json"
  : > "$tmp/finish.log"
  : > "$tmp/docker.log"
  PROMPT_CASE="$2" RUN_EXIT="$3" "$runner" pendulum_g 2 "$1" || rc=$?
  test "$rc" = "$4"
  if [ "$2" = ok ]; then
    test "$(cat "$tmp/docker.log")" = run
  else
    test ! -s "$tmp/docker.log"
  fi
  test "$(cat "$tmp/finish.log")" = "trial finish $name --reason agent_exited --agent-end $record"
  python3 - "$record" "$rc" "$2" <<'PY'
import json
import sys
from pathlib import Path

record = json.loads(Path(sys.argv[1]).read_text())
assert record["kind"] == "agent_infra_error" and record["cause"] == "startup", record
assert sys.argv[2] in record["detail"], record
assert ("docker run" if sys.argv[3] == "ok" else "trial prompt") in record["detail"], record
PY
  echo "ok prompt=$2 docker_exit=$3 status=$rc"
}

check_startup_error 1 ok 125 125
check_startup_error 3 failed 0 9
check_startup_error 4 partial 0 9
check_startup_error 5 empty 0 1
check_startup_error 6 blank 0 1

: > "$tmp/finish.log"
RUN_EXIT=0 "$runner" pendulum_g 2 2
test "$(cat "$tmp/finish.log")" = "trial finish parity-pendulum_g-s2-r2 --reason agent_exited"
echo "ok normal exit"
