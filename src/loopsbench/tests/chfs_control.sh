#!/usr/bin/env bash
# Verify the pinned three-phase ChFS test selection with no model calls.
set -eu
p=$(realpath "${1:?supply the generated distributed-fs-chfs directory}")
test "$(basename "$p")" = distributed-fs-chfs
mode=${2:-blank}
mounts=()
case "$mode" in
  blank) ;;
  oracle) mounts+=(-v "$p/solution:/solution:ro") ;;
  *) echo 'Use blank or oracle' >&2; exit 2 ;;
esac
image=$(docker build -q "$p/environment")
docker run --rm -i --network none --cpus 4 --memory 8g -v "$p/tests:/tests:ro" \
  "${mounts[@]}" -e TEST_DIR=/tests "$image" bash -s "$mode" <<'SH'
set -eu
cd /workspace
if [ "$1" = oracle ]; then bash /solution/solve.sh; fi
rc=0
timeout --kill-after=5s 7200 bash /tests/_loopsbench/run-tests.sh >/tmp/chfs.log 2>&1 || rc=$?
tail -10 /tmp/chfs.log
if [ "$1" = oracle ]; then
    test "$rc" = 0
    grep -Eq '=+ 3 passed[, ]' /tmp/chfs.log
else
    test "$rc" = 1
    grep -Eq '=+ 3 failed[, ]' /tmp/chfs.log
fi
cd build
python3 - <<'PY'
import ast
import json
from pathlib import Path
import subprocess

nodes = ast.walk(ast.parse(Path("/tests/test_outputs.py").read_text()))
filters = [
    ast.literal_eval(node.args[1]) for node in nodes
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "_ctest"
]
assert len(filters) == 3
groups = []
for i, pattern in enumerate([None] + filters):
    args = ["ctest", "--show-only=json-v1"]
    if pattern:
        args.extend(["-R", pattern])
    tests = json.loads(subprocess.check_output(args))["tests"]
    groups.append({t["name"] for t in tests})
    print("all" if not pattern else f"phase {i}", len(tests))
assert list(map(len, groups)) == [70, 9, 25, 36], "Unexpected ChFS test counts"
assert groups[0] == set.union(*groups[1:]), "ChFS filters do not cover all tests"
PY
SH
