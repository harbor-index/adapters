#!/bin/bash
set -euo pipefail
mkdir -p /logs/verifier
if [ "$(id -u)" -ne 0 ]; then
    echo "ClassEval verifier must start with a trusted root controller" >&2
    exit 1
fi
# The controller writes the final result; the Python code drops privileges
# before running contestant code. Do not let the worker write canonical logs.
chown root:root /logs/verifier
chmod 0755 /logs/verifier
rm -f /logs/verifier/reward.txt /logs/verifier/details.json /logs/verifier/unittest.log
exec python /tests/grade.py --candidate /app/solution.py --tests-dir /tests --output-dir /logs/verifier
