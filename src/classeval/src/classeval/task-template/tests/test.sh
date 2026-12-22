#!/bin/bash
set -euo pipefail
mkdir -p /logs/verifier
rm -f /logs/verifier/reward.txt
if [ "$(id -u)" -eq 0 ]; then
    # Upstream tests expect chmod-read-only files to reject writes.
    # Root bypasses those permissions; evaluate under an ordinary account.
    chown nobody:nogroup /logs/verifier
    exec su -s /bin/sh nobody -c 'python /tests/grade.py --candidate /app/solution.py --tests-dir /tests --output-dir /logs/verifier'
fi
python /tests/grade.py --candidate /app/solution.py --tests-dir /tests --output-dir /logs/verifier
