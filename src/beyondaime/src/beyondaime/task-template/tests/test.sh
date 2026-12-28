#!/bin/bash
set -eu
# Leave neither reward format behind if this invocation fails.
mkdir -p /logs/verifier
rm -f /logs/verifier/reward.txt /logs/verifier/reward.json
exec /usr/local/bin/python3 -I -S /tests/verify.py /app/answer.txt {answer} /logs/verifier/reward.txt
