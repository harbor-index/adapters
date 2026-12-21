#!/usr/bin/env bash
# Use the prepared parity task. No agent runs or workspace changes precede grading.
set -eu
p=$(realpath "${1:?supply the path to harbor-tasks/distributed-fs-chfs}")
test "$(basename "$p")" = distributed-fs-chfs
image=$(docker build -q "$p/environment")
docker run --rm -i --network none --cpus 4 --memory 8g -v "$p/tests:/tests:ro" -e TEST_DIR=/tests "$image" bash -s <<'SH'
set -eu
cd /workspace
bash /tests/_loopsbench/run-tests.sh
cd build
python3 - <<'PY'
import ast
from pathlib import Path
import subprocess

nodes = ast.walk(ast.parse(Path("/tests/test_outputs.py").read_text()))
filters = [
    ast.literal_eval(node.args[1]) for node in nodes
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "_ctest"
]
assert len(filters) == 3
for i, pattern in enumerate([None] + filters):
    args = ["ctest", "-N"]
    if pattern:
        args.extend(["-R", pattern])
    text = subprocess.check_output(args, text=True)
    print("all" if not pattern else f"phase {i}", text.rstrip().splitlines()[-1])
PY
SH
