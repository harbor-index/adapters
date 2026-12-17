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
  prompt) echo prompt ;;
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

name=parity-pendulum_g-s2-r1
rc=0
RUN_EXIT=125 "$runner" pendulum_g 2 1 || rc=$?
test "$rc" = 125
test "$(cat "$tmp/docker.log")" = run
record="$EMBODIEDLAB_DATA/trials/$name/agent_end.json"
test "$(cat "$tmp/finish.log")" = "trial finish $name --reason agent_exited --agent-end $record"
python3 - "$record" <<'PY'
import json
import sys
from pathlib import Path

record = json.loads(Path(sys.argv[1]).read_text())
assert record["kind"] == "agent_infra_error" and record["cause"] == "startup", record
assert "125" in record["detail"], record
PY
echo "ok failed launch"

: > "$tmp/finish.log"
RUN_EXIT=0 "$runner" pendulum_g 2 2
test "$(cat "$tmp/finish.log")" = "trial finish parity-pendulum_g-s2-r2 --reason agent_exited"
echo "ok normal exit"
